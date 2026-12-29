<p align="center">
  <img src="build/python-appimage/usr/share/icons/hicolor/256x256/apps/io.github.rmccann_hub.Platterpus.png" alt="Platterpus" width="120">
</p>

# Platterpus

Platterpus rips audio CDs on Linux to verified FLAC, the way Exact Audio Copy (EAC) does on Windows. It is for anyone who wants an exact, checked copy of their CDs: download one file, open it, and it sets itself up.

**A secure, EAC-style CD ripper for Linux (FLAC, WAV, WavPack, MP3, ALAC, AIFF, Opus, Vorbis, AAC).** Aims for EAC-equivalent (Exact Audio Copy) archival quality on Linux, packaged as a single-file AppImage. It drives the [`cyanrip`](https://github.com/cyanreg/cyanrip) ripping engine and verifies every rip against AccurateRip and CTDB.

> **Status: v0.7.143, pre-1.0.** An early release for wider testing, checked on real hardware on Bazzite KDE; what changed in each release is in [`CHANGELOG.md`](CHANGELOG.md). This page describes the newest code, so anything it mentions that the changelog lists under *Unreleased* comes with the next release; the longer story is under [Testing status and release history](#testing-status-and-release-history).

## Installation

Two ways to get Platterpus, and a third for contributors. Every way sets itself up the
first time it opens, and [Getting started](#getting-started), just below, walks through
that and your first rip.

### Which way to install

![Three ways to install Platterpus, side by side. The AppImage, recommended and outlined: for most people, no terminal and nothing else to install; download one file, allow it to run, double-click it; it ends up in ~/Applications once you accept its offer to add itself to your menu; it updates through Help, Check for updates. pipx: for people at home in a terminal with Python 3.12 or newer; pipx install platterpus; it updates with pipx upgrade. From source: for contributors; git clone, then bash dev-setup.sh; it lives in the checkout's .venv folder and updates with git pull.](docs/diagrams/install-ways.svg)

In words: if you will change Platterpus's own code, install from source. If
not, and you want a `platterpus` command in your terminal and have Python 3.12 or newer,
use pipx. Otherwise, and if you are not sure, use the AppImage, which is the recommended
way.

| Way | For | What you do | Where it ends up | How it updates |
|---|---|---|---|---|
| **AppImage** (recommended) | Most people: no terminal, nothing else to install | Download one file, allow it to run, double-click it | `~/Applications/platterpus-x86_64.AppImage`, once you accept its offer to add itself to your menu | **Help → Check for updates…** |
| **pipx** | People at home in a terminal who want `platterpus` on their `PATH` | `pipx install platterpus` (Python 3.12 or newer) | pipx's own environment, with `platterpus` on your `PATH` | `pipx upgrade platterpus` |
| **From source** | Contributors | `git clone`, then `bash dev-setup.sh` | The checkout's `.venv/`, linked as `~/.local/bin/platterpus`, with a menu entry | `git pull && pip install -e .` |

Every way runs the same first-run setup of the ripping tools, shown in
[What the first launch sets up](#what-the-first-launch-sets-up).

### Easiest — download one file, no terminal (recommended)

1. **Download** `platterpus-x86_64.AppImage` from the **[Releases page](https://github.com/rmccann-hub/Platterpus/releases/latest)** (one file).
2. **Allow it to run** (a one-time Linux step — a downloaded program isn't
   runnable until you say so):
   - **KDE (Dolphin):** right-click the file → **Properties** → **Permissions** → tick **Is executable** → OK.
   - **GNOME (Files):** right-click → **Properties** → **Permissions** → enable **Allow executing file as program**.
3. **Double-click it**, and carry on from step 2 of [Getting started](#getting-started).

Updating later: **Help → Check for updates…** — the app updates itself.

### Easy second option — one command with pipx

Comfortable with a terminal? A single copy-paste installs Platterpus from PyPI
and puts it on your `PATH` (the GUI still runs the first-run setup of the
ripping stack, as in Getting started):

```bash
pipx install platterpus    # then run:  platterpus
```

Don't have pipx? `sudo dnf install pipx` (Fedora/Bazzite) or `sudo apt install
pipx` (Ubuntu/Debian). Upgrade later with `pipx upgrade platterpus`. (To run
unreleased/dev code from a checkout instead, see
[Method B](#method-b--pipx-recommended-for-technical-users).)

Testing, developing, or setting up by hand? [Manual setup (for testers and developers)](#manual-setup-for-testers-and-developers) has the one-command installer, the supported distributions and the seven manual steps.

## What the first launch sets up

![What the first launch sets up. On the left, the questions in the order Platterpus asks them: 1, Add app shortcut?, only for an AppImage not in your menu yet; 2, Install the ripping tools and set up your drive?, only when cyanrip cannot be reached, where No leaves a Set up… button and opens nothing else; 3, the Set up Platterpus window; 4, Set up drive, which opens by itself when setup finishes, or is asked about once for a drive with no read offset; 5, insert a CD and rip. On the right, the setup window's eight steps in order: Distrobox, the container backend podman, the ripping container, flac and metaflac in the container, the cyanrip ripper in the container, the export of the tools to ~/.local/bin, the Platterpus fork of cyanrip, and the optional cd-paranoia cache probe. Each is skipped when it is done already, and setup stops at the first that fails.](docs/diagrams/first-launch.svg)

In words: when you open it, an AppImage that is not in your applications
menu yet offers **Add app shortcut?**; yes moves it to `~/Applications` and adds the menu
entry. Then, if Platterpus cannot reach cyanrip, it asks **Install the ripping tools and
set up your drive?** No leaves a **Set up…** button in the main window and opens
nothing else. Yes runs the setup window and then opens **Set up drive** by itself. If
cyanrip is already reachable but the selected drive has no read offset, Platterpus asks
once whether to set the drive up. After that, you insert a CD and rip. (The order is
`ui/main_window_provision.py`'s `_make_first_run_offers`; the drive offer is
`ui/main_window_drive.py`.)

The setup window, **Set up Platterpus**, runs these steps in order. Each one checks
first and is skipped when it is already done, and setup stops at the first step that
fails (`deps/host_setup.py`). **Settings → Run setup again…** opens the same window.

| Step | What it puts in place |
|---|---|
| 1. Distrobox | The tool that runs another Linux's programs in a container |
| 2. Container backend (podman) | What Distrobox runs containers with |
| 3. The `ripping` container | A Fedora container, kept apart from your system |
| 4. flac + metaflac (in container) | FLAC decoding and tag writing |
| 5. cyanrip ripper (in container) | The stock cyanrip package, which brings every library the fork needs |
| 6. Export tools to `~/.local/bin` | The wrappers your computer calls to reach the container |
| 7. Platterpus fork of cyanrip (build + export) | The approved fork build, made from source; if it fails, the stock cyanrip from step 5 keeps working |
| 8. cd-paranoia cache probe (optional) | Measures your drive's audio cache; without it only that verdict stays unmeasured |

**Every time it starts**, Platterpus checks in the background the programs and libraries
it uses (cyanrip, metaflac, MusicBrainz Picard, musicbrainzngs, flac, ffmpeg,
cd-paranoia and numpy; `deps/registry.py`), and interrupts only when one a rip needs is
missing. A missing one comes with its fix:

| What is missing | How Platterpus offers to fix it |
|---|---|
| MusicBrainz Picard (optional) | Installs it after one OK, as a Flatpak |
| The ripping tools: cyanrip, flac, metaflac, cd-paranoia | **Settings → Run setup again…** |
| Anything else, such as ffmpeg | A search string to copy into your system's package manager |

Those are the dependency subsystem's three tiers (`Tier` in `deps/registry.py`): install
after one OK, a queue of pending installs, and a copyable search string. No dependency
uses the queue today.

<!-- getting-started:begin — generated by scripts/emit_getting_started.py from src/platterpus/guide/getting-started.md; edit that file, not this -->
## Getting started

This guide takes you through your first archival rip: one ordinary audio CD, from
downloading Platterpus to a folder of verified FLAC files. Allow about twenty minutes
for the setup, plus the rip itself, which depends on the disc and the drive.

You need an audio CD, a CD, DVD or Blu-ray drive, and an Internet connection, because
the disc is looked up on MusicBrainz and checked against AccurateRip and CTDB.

Words in bold, like **Start rip**, are labels you will see in the app, spelled as
they appear there.

![Four steps in a row. 1, download the AppImage and open it. 2, answer Yes when Platterpus offers to install the ripping tools: cyanrip goes into its own container, in up to 20 minutes. 3, Set up drive opens by itself: press Save offset, once per drive. 4, insert the disc, check the album, press Start rip and read the verdict. After an update, a reinstall or a firmware change, the drive is checked again by itself the next time an audio CD is in.](src/platterpus/guide/diagrams/setup-steps.svg)

### 1. Download Platterpus and open it

Download `platterpus-x86_64.AppImage` from the project's Releases page on GitHub. It
is one file: there is nothing to install.

Before it can run, your system has to be told that the file is a program. In your
file manager, right-click the file, open its properties, and on the permissions page
tick the option that lets it run as a program: in KDE's Dolphin it is *Is executable*,
in GNOME's Files *Allow executing file as program*. Then double-click it.

### 2. Let Platterpus set itself up

The first time it opens, Platterpus may offer to add itself to your applications
menu. Accept if you want it there.

It then asks **Install the ripping tools and set up your drive?**, one question for
both. The ripping tool, cyanrip, runs in a small container, apart from the
rest of your system, and Platterpus installs it for you. Answer **Yes**. The first
time it takes up to twenty minutes. If your system has no Distrobox or container
runtime yet, setup installs those two on it, and asks for your password once. When it
is done, **Set up drive** opens by itself (section 3), with no second question. Nothing
here needs a terminal.

![How Platterpus reaches its ripping tool. Platterpus, the window you use, hands the rip to cyanrip, which runs in a small container called ripping so it never touches the rest of your system, and reads your CD drive. Platterpus looks the disc up on MusicBrainz, the Cover Art Archive and CTDB itself, and the rip goes into your music folder, one folder per album.](src/platterpus/guide/diagrams/how-it-reaches-cyanrip.svg)

If you said no, the main window says the ripping tools are not installed yet, with a
**Set up…** button; nothing else opens, then or when you next start Platterpus.
To run setup later, or again, use that button, or **Settings → Run setup again…**,
which opens the same window.

From then on, each time it starts, Platterpus checks in the background the programs
and libraries it uses (cyanrip, flac, metaflac, ffmpeg, cd-paranoia, Picard,
musicbrainzngs and numpy) and interrupts only when one a rip needs is missing. Each
missing one comes with a way to get it: Picard is installed for you after one OK, the
ripping tools by running setup again, and anything else by a search string to copy into
your system's package manager.

### 3. Set up your drive

Every drive starts reading a few samples early or late. The *read offset* corrects
that, and a rip is only bit-perfect, and only matches AccurateRip, when it is right.
You set it once per drive.

If you answered **Yes** in section 2, this window opens by itself when setup is done.
You can also open it any time with
**Settings → Set up drive…**, which opens the same window.

For most drives the offset is already known from AccurateRip's list of drives and is
filled in for you: press **Save offset**. No disc is needed. If your drive has no
offset from anywhere, the window searches for it by itself when an audio CD that
AccurateRip knows is in the drive, or press **Find offset from this disc**. A value
found this way is saved only when two or more of the disc's tracks agree on it. Once
the drive has an offset, the same button reads **Check the offset with this disc**.
You can always type an offset into **Read offset (samples):** by hand, from
AccurateRip's published list of drive offsets if Platterpus does not recognise your
drive.

After any change (a new install, a reinstall, an update of Platterpus or cyanrip, a
rebuilt ripping container, a firmware or kernel update) Platterpus checks the drive
again by itself the next time an audio CD is in: Set up drive opens, measures
everything again, keeps your saved offset, and saves a short drive review of what
changed. **Later** puts it off until the next start.

### 4. Look at the settings

Open **Settings → Configure Platterpus…**: the defaults are already the archival ones, so for your
first rip you do not need to change anything:

| Setting | Default | What it gives you |
|---|---|---|
| **Output format:** | FLAC | Lossless, and the file every other format is made from |
| AccurateRip | always on | Every rip is checked against other people's rips of the disc |
| **Verify with CTDB after a rip** | on | A second check, against the CUETools database |
| **Extra matching reads to trust a track** | 2 | A track AccurateRip cannot confirm is read again until three reads are identical |
| **Cover art:** | embedded | The front cover inside every file |
| **Write an EAC-compatible log beside each rip** | on | A log in the layout Exact Audio Copy users know, beside cyanrip's own log and the report; untick it if you do not want the third file |

Your music goes under **Output directory:**, one folder per album.

### 5. Insert the disc

This is the main window, part by part. The guide's steps from here on happen in it.

![A numbered map of the main window, top to bottom. 1, the menus: File, Rip, Tools, Settings and Help. 2, the drive list, with Refresh, Rescan disc and Eject. 3, the disc: the MusicBrainz match, the read offset, the cover art and Disc details. 4, the album: Album artist, Album title and Year. 5, the track list. 6, Start rip and Cancel. 7, the progress bar and the status line, where the verdict appears when a rip ends. 8, the Details and Live log tabs. 9, the rip's files: View log, View report, View cue, Open rip folder and Report bundle.](src/platterpus/guide/diagrams/main-window.svg)

Put the CD in the drive. If you have more than one drive, choose the one the disc is
in from the drive list at the top of the window. Platterpus reads the disc and looks it
up on MusicBrainz.

If more than one release matches, **Pick a MusicBrainz release** asks which one is
yours. Choose the one whose country, year and barcode match your copy.

If MusicBrainz does not match the disc, it may still have the release: use
**Rip → Find the release by hand…** to search by artist and album, paste the link
to the release's MusicBrainz page, or type the barcode from the case. Each release
found says how well its track count and lengths fit your disc, and one that does not
fit is asked about before it is used. If MusicBrainz has no release for the disc at
all, **Rip → Rip as unknown album…** rips it with placeholder names. Type the real
ones over them first: they name the folder, the files and the tags.

The album appears: **Album title:**, **Album artist:**, **Year:** and the track list.
Correct anything that is wrong here. What you see is what is written into the files.

### 6. Rip

Press **Start rip**. Every track is ripped unless you untick it in the track list.

The progress bar shows how far the rip has got, with the track being read and an
estimate of the time left. You can press **Cancel** at any time.

### 7. Read the verdict

When the rip finishes, a verification banner appears above the results and stays
there. Its words say the result; the colour only repeats them:

| Banner | What it means | What to do |
|---|---|---|
| Green, *Bit-perfect* | Every track matches other people's rips of the same disc in AccurateRip. This is the archival standard. | Nothing: keep the files, the logs and the report together. |
| Amber | Some tracks matched and some did not. The table below the banner says which. | Read section 9. |
| Grey | AccurateRip has no rips of this disc to compare with. That is not a failure, but the audio has not been checked against anyone else's. | Look at the CTDB result, the other check. |

The per-track results are in the table below the banner, and the CTDB result is on
the **Details** tab.

### 8. What you get

In the album's folder:

- one FLAC file per track, tagged, with the cover art inside it;
- a cue sheet, the map of the disc's tracks;
- cyanrip's log, the record of the rip, which cyanrip can verify was not edited;
- the report, `.platterpus.json`, with every result in a form a program can read;
- the EAC-style log, unless you turned it off.

Keep the logs and the report with the music. They are the proof of what was read.
**View log** opens the log inside Platterpus. If you set **Move finished rips to:** in
Settings, the album's folder moves into your library once every check after the rip
has finished.

### 9. If a track is not fully verified

Two results deserve a second look:

- *One frame only*: AccurateRip matched one frame of the track, 1/75 of a second,
  and nothing else. The rest of the track is not verified.
- A track that needed heavy re-reading, or whose reads never agreed: the drive could
  not read it the same way twice.

Clean the disc and rip it again. **Help → User Guide** explains every result in
full, and how to compare the new rip with the last one.
<!-- getting-started:end -->

---

## At a glance

**What is in it.** **No-terminal first-run setup** (the AppImage adds itself to your menu; a guided wizard installs the ripping stack), **read-offset auto-fill** from the bundled AccurateRip drive list, **cyanrip as the single ripping backend** (KDD-18; the Platterpus fork is KDD-32/33), **multiple output formats** (FLAC is always the lossless master; WavPack, MP3, WAV, ALAC, AIFF, Opus, Vorbis and AAC are derived from it), **goal presets** (Fast verified / Archival exact / Portable), an at-a-glance **verification verdict** (AccurateRip + CTDB) with a JSON rip report beside the log, **in-app updates**, **cover art** from the Cover Art Archive, **filing finished rips into your library folder**, and an **EAC-compatible companion log**, written beside every rip by default (as Exact Audio Copy writes its own), with a per-track EAC CRC32 column. It is validated on real hardware (Bazzite, Pioneer BDR-209D). This is an early release for wider testing: expect rough edges, and please [open an issue](https://github.com/rmccann-hub/Platterpus/issues) for anything you hit.

- **Linux only.** Primary target is Bazzite KDE Plasma 6; should work on any modern desktop Linux running Qt 6 (Fedora, Arch, Ubuntu, Tumbleweed).
- **Runs cyanrip inside Distrobox.** The GUI calls the host-exported `cyanrip` binary; it never bundles cyanrip, and the guided wizard installs it inside the container. This is intentional — see [PLANNING.md §8 KDD-07](PLANNING.md).
- **Single-file AppImage** for the GUI itself; no system-level installs required.
- **No terminal prompts from the ripper** — the GUI queries MusicBrainz directly, then runs cyanrip offline with the chosen release's tags, so its interactive prompt never surfaces.
- **Choose your output format** — FLAC (default), WavPack, MP3, WAV, ALAC, AIFF, Opus, Vorbis or AAC. FLAC is always produced as the lossless master; other formats are derived from it, so you never lose the archival copy. See [Audio output](#audio-output-what-you-get-what-you-dont).
- **Distribution model:** AppImage primary, `pipx` secondary.
- **Check an old rip** — **File → Check an old rip…** checks a folder of FLAC files from an earlier rip, by Platterpus or another ripper, against AccurateRip and CTDB: per track, verified, wrong or not in either database. A rip made with the wrong read offset is named with the number of samples, and corrected copies can be written into a new folder; your original files are never changed.

### Overread on the Pioneer BDR-209D

> **On the Pioneer BDR-209D, leave Overread (`-O`) off: it gains nothing there.** With stock cyanrip 0.9.3, before the fork, it stopped a rip at the last track's lead-out for about 23 minutes (2026-07-22, reproduced the next day; [`docs/dependency-contracts.md`](docs/dependency-contracts.md)). The fork's builds from `.24` read past the edge once and write a refused frame as silence, and on 2026-11-17 the over-read probe (`--run-script overreadprobe`) ran `.34` with `-O` at both edges of the reference disc on this drive: each track read in under 90 seconds with no read stall, the drive refused every frame outside the disc, and the last track's CRC was the same as without `-O` ([round 41 lap 6](docs/handshake/outbound/round-41-lap-06.md), S11). Platterpus only passes the flag; the read is cyanrip's.

---

## Capability & EAC-parity matrix

Where Platterpus stands against EAC-equivalent archival quality: what it has, what's missing, whether each gap is closeable, and — if closing it needs an upstream pull request — from which project's maintainer. **✅ have it · ⚠️ partial · ❌ not yet.** Maintainers: **cyanreg** = [cyanrip](https://github.com/cyanreg/cyanrip), **rocky** = [libcdio-paranoia](https://github.com/libcdio/libcdio-paranoia), **itismadness** = [OPS/Orpheus Logchecker](https://github.com/OPSnet/Logchecker).

| Capability | Status | Reachable? — how / who |
|---|---|---|
| Bit-perfect audio, CRC-provable | ✅ | Have it — AccurateRip + CTDB CRCs |
| AccurateRip verify (v1 + v2) | ✅ | Have it |
| CTDB audio-CRC verify | ✅ | Have it — CRC hardware-validated (KDD-16) |
| CTDB submission (sending verified rips, as EAC's CTDB plugin does) | ⚠️ | Built and switched off: Platterpus builds a submission exactly as CUETools does and decides which rips qualify, but sends nothing until the proof on our own PC passes and the owner says so (TASKS R43; Settings shows the row greyed out) |
| A track the drive cannot read: say so, and give up on it | ✅ | Have it since 0.7.138, with the fork's `.39` or later: a track nothing verifies is marked *unreadable on this drive*, with each read's own time, and *Stop this track* ends its re-reads and goes on to the next, as EAC lets you (TASKS R49). *Stop this track* confirmed on a damaged disc on the reference drive on 2026-12-19 |
| EAC-style log + per-track EAC CRC32 column + software-version provenance | ✅ | Have it — written beside every rip by default, as EAC writes its own (Settings can turn it off) |
| MusicBrainz tags · front/back/booklet art · UPC/catalog/label · ReplayGain | ✅ | Have it; lyrics from LRCLIB too, off unless you turn them on (exact matches only) |
| AppImage · zero-terminal setup · in-app update · FLAC master + WavPack/MP3/WAV/ALAC/AIFF/Opus/Vorbis/AAC | ✅ | Have it |
| Gap / `INDEX 00` pre-gap detection | ✅ | Have it, on the Platterpus fork, which carries PR **#115**'s sub-channel pregap reader (`pregap.c`). On the reference disc it finds every pregap EAC finds, to the hundredth of a second (`output_reference/cyanrip_fork_flac/`, 2026-08-04, held by `tests/test_fork_rip_eac_parity.py`), and writes them into the cue as `INDEX 00` (on the 2026-10-07 run, the same nine tracks as EAC's cue). **Track 9 is one frame from EAC's:** the fork's `.40`, the approved build since 2026-12-26, reads its pregap as 95 frames in every rip, in the log and the cue alike, where EAC reads 94 and EAC's own page allows its gap lengths to be 2 to 3 sectors out (`docs/eac-parity.md` Part F, F3 row 21). Stock cyanrip 0.9.3 finds none |
| HTOA (audio hidden before track 1) | ➖ | Out of scope: such discs are rare, none has been tested, and ripping that audio is not offered ([`docs/eac-parity.md`](docs/eac-parity.md)) |
| Test & Copy (two full passes) | ✅ | Have it (KDD-30) — cyanrip `-Z` re-read consensus *is* the two-reads-agree guarantee; a confirmed track renders as a matching **Test CRC / Copy CRC** pair, and *Verify every track* runs it disc-wide |
| Cache-defeat *verdict* | ⚠️ | Built, and it started by itself on the reference drive (0.7.138); stopping it part way is still to be confirmed there (KDD-29, TASKS R53) — **measured** with `cd-paranoia -A` (libcdio's copy of cyanrip's own read engine), and since 2026-11-12 it runs **by itself, once per drive**, the first time *Set up drive* opens with an audio CD in the drive (*Skip check* stops it; a firmware update makes it due again). Until it has run on a drive, that drive's logs say "(unknown)", never a faked "Yes", and a rip says so in a note. Before this it ran only when *Analyze cache* was pressed, so most drives never had a verdict |
| Log integrity checksum (ours, openly verifiable) | ✅ | Have it (KDD-28) — a plain SHA-256 of the log text, at least as strong as EAC's and checkable with `sha256sum` (no secret key). Clearly labelled *not* an EAC checksum |
| C2 error pointers | ✅\* | **Aligned with EAC archival best practice — which *disables* C2.** The perfect-rip guide leaves C2 unchecked *even when the drive supports it* (drives falsely report clean reads while dropping C2 internally); the archival path relies on re-reads + AccurateRip/CTDB. So "no C2" is correct, not a gap. The drive tests do ask each drive for them, and the drive report says what it did, beside what it declares |
| Signed EAC log checksum | ❌ | **Never** — signing our log as EAC forges provenance (bannable fake log). No PR, ever |
| Elite-tracker (RED/OPS/Orpheus) log acceptance | ❌ | Out of scope — *identity-walled* (checkers score cyanrip 0 regardless of audio). Honest path: rip with a ripper the log checkers accept, or a 2-PR chain **cyanreg → itismadness** (low odds) |

**In short:** everything that *proves* a good archival rip — bit-perfect audio, AccurateRip + CTDB verification, a measured cache-defeat verdict (taken by itself once per drive from 2026-11-12), Test & Copy, an openly-verifiable log checksum, tags, art, provenance — is in place. Each of those was closed with **equal-or-stronger rigor than EAC, honestly labelled as ours** — we never forge EAC's output. Pre-gap detection, the gap this sentence used to name, is closed on the fork: it finds every pregap EAC finds, and track 9's, one frame longer than EAC's, now reads the same in every rip (`docs/eac-parity.md` Part F, F3 row 21). The reference disc's two hard tracks are now verified in every rip: in five rips in a row on 2026-11-11, track 3 came straight from the drive right each time and track 5 was verified by the automatic, labelled CTDB repair, where EAC's own re-rip of 2026-11-12 verified neither ([`docs/eac-parity.md`](docs/eac-parity.md), TL;DR item 1 and G.7). Hidden track-one audio (HTOA) is out of scope. The rest is either *never* (signed checksum = forgery), *aligned with best practice* (C2 stays off), or *identity-walled* (elite-tracker acceptance). Contributor detail: [`docs/cyanrip-fork.md`](docs/cyanrip-fork.md) Parts C and D (what we want from upstream, and the PR roadmap) and Part A §10.

### Point-by-point vs. the EAC "perfect rip" checklist

Mapped directly to the settings the *Archival-Grade Extraction* master guide calls out for EAC 1.8 (`docs/archive/archival-extraction-guide-2026-06.md`). ✅ matches · ⚠️ partial/in-progress · ➖ deliberately N/A.

| EAC "perfect rip" setting | Platterpus / cyanrip equivalent | Match |
|---|---|---|
| **Secure Mode** — re-read sectors until statistical parity | cyanrip paranoia = **max** + `-Z N` consensus re-read (re-reads a track until N+1 reads are identical) | ✅ |
| **Accurate Stream** drive feature | no equivalent setting. On the Platterpus fork the EAC-compatible log shows what the drive *declares*, never a measured use: `(not determined; the drive declares it supported, not measured)` (or `unsupported`). A ripper that prints no declaration, such as stock cyanrip, still reads `(not reported by the ripper)` | ➖ |
| **Drive caches audio data** → flush cache between re-reads (cache-defeat) | libcdio-paranoia attempts cache-defeat every rip, and *Set up drive* **measures** the verdict with `cd-paranoia -A` — libcdio's own copy of that same read engine — recording a real Yes/No per drive into the EAC-compatible log (KDD-29). Since 2026-11-12 the measurement starts **by itself, once per drive**, when *Set up drive* opens with an audio CD in (it used to wait for *Analyze cache* to be pressed, so most drives never had one); it has started by itself on the rig, and stopping it part way is still to be confirmed there. A drive not yet measured, or inconclusive, stays honestly "(unknown)", never a faked "Yes" (KDD-25) | ⚠️ |
| **C2 error info — leave UNCHECKED** (disable, even if supported) | We don't use C2 → **exactly what the guide prescribes** | ✅ |
| **Read sample offset correction** | applied via cyanrip `-s`, value from the bundled AccurateRip drive DB (by model, e.g. `+667`), found from a disc AccurateRip knows (cyanrip's `-f`, in *Set up drive* since 2026-11-25), or typed by hand. Beyond EAC's one-shot "Key Disc" probe, **every rip that matches the AccurateRip consensus re-confirms the offset on your own drive** and promotes its trust line to *confirmed* (KDD-31) — the same corrected result, continuously re-proven | ✅ |
| **Overread into Lead-In/Lead-Out** — off unless firmware-verified | off by default, as the guide says: the few samples the read offset pushes past the disc's edge are filled with silence, which is what EAC does with overread off (tracks 1 and 14 match EAC and AccurateRip). **Settings → Configure Platterpus… → Overread** reads the real outermost samples (cyanrip `-O`) for a drive that supports it; the BDR-209D does not (above) | ✅ |
| **Allow speed reduction** on scratches | From 0.7.144, Platterpus's adaptive read-speed ladder reads a disc with read errors again a rung slower each time (8×, 4×, 2×, through cyanrip `-S`), then more strictly. A drive that refuses the slower speed, or takes it and reads as fast as before, like the BDR-209D, is found out after one such pass and re-read more strictly instead; *Set up drive* also measures once per drive whether it slows down when asked, and then not even that pass is spent on a drive that does not (TASKS R457). Not yet proven on a drive that obeys (TASKS R456). EAC slows the drive during its own read; how, its *Extraction Technology* page does not say | ⚠️ |
| **Gap/Index — Detection Method A, Secure** | the Platterpus fork reads each pregap from the sub-channel (PR #115's reader, carried) and finds every pregap EAC finds on the reference disc, to the hundredth of a second; they are written into the cue as `INDEX 00`. **Track 9 is one frame from EAC's:** the fork's `.40`, the approved build since 2026-12-26, reads its pregap as 95 frames in every rip, in the log and the cue alike, where EAC reads 94 and EAC's own page allows its gap lengths to be 2 to 3 sectors out (`docs/eac-parity.md` Part F, F3 row 21) | ✅ |
| **AccurateRip** verify | v1 + v2 (+ offset-variant) | ✅ |
| **CTDB** verify | present — CRC hardware-validated (KDD-16) | ✅ |
| **FLAC** `-8 -V -j` (max compression + decode-verify + threads) | cyanrip FLAC at maximum compression → post-rip **FLAC verify (decodes clean)** | ✅ |
| **WAV** uncompressed baseline | WAV output (basic tags only: no album artist, no cover art — the UI warns) | ✅ |
| **WavPack** hybrid `-c` + `-m -v` | WavPack **lossless**, encoded from the verified FLAC master. After every encode, the `.wv` and its master are decoded and their PCM compared, which is a stronger proof than `-v`. The hybrid's lossy half is what the MP3 output is for | ✅ |
| **LAME** `-V 0 -q 4` (dodge the r6147 `noise_shaping_amp` bug) | MP3 is encoded by **ffmpeg** VBR, not `lame.exe -q 0..3` — so that LAME-specific footgun **isn't in our path** | ➖ |
| **Vorbis / APEv2 / ID3** tags per format | FLAC→Vorbis (cyanrip), MP3/WavPack tags via ffmpeg | ✅ |
| **Signed EAC log checksum** | **never** — signing our log as EAC forges provenance | ➖ (refused) |

---

## Ripping backend: cyanrip

The GUI drives a single ripping engine: [**cyanrip**](https://github.com/cyanreg/cyanrip) — actively maintained, EAC-equivalent archival quality. There's no backend setting or toggle; cyanrip is it. (The project originally used a different ripper, whose cd-paranoia has a known bug at read offsets **over 587 samples** that can fail tracks — e.g. the Pioneer BDR-209D's +667; cyanrip applies the offset correctly with its own paranoia even past that threshold, which is why we switched. See [KDD-18](PLANNING.md).)

The GUI does the MusicBrainz lookup itself and then runs cyanrip **offline** — with `-N` (no network metadata lookup) and the chosen release's tags fed in via `-a`/`-t` — so cyanrip's own interactive prompt never surfaces and the rip needs no in-container network. Cover art is fetched separately by the GUI from the Cover Art Archive.

### What happens when you rip

![One rip in nine numbered steps, in three dashed groups. On your computer: 1, Platterpus looks the disc up on MusicBrainz itself; 2, you check the tags and press Start rip; 3, it builds cyanrip's command, with -N so cyanrip makes no lookup of its own, your tags and the drive's offset; 4, ~/.local/bin/cyanrip, the Distrobox export, enters the container. Inside the Distrobox container named ripping: 5, cyanrip reads the CD into the FLAC master, the cue sheet and its own log, and checks each track against AccurateRip; 6, a track AccurateRip did not confirm is read again. Back in Platterpus, after the rip: 7, cover art, tags and the other formats, made from the FLAC, which is always kept; 8, the CTDB check, the FLAC check and the copies' check; 9, the report and the EAC-style log, beside the music.](docs/diagrams/rip-path.svg)

In words: Platterpus looks the disc up on MusicBrainz itself, and you check
the tags. It then runs cyanrip through the `~/.local/bin/cyanrip` wrapper, which enters
the `ripping` container, with `-N` so cyanrip makes no lookup of its own, your tags
passed in, and the drive's offset. cyanrip writes the FLAC master, the cue sheet and
its log, and checks each track against AccurateRip; a track AccurateRip did not confirm
is read again. Then Platterpus puts in the cover art and tags, makes any other format
from the FLAC (which is always kept), checks the rip against CTDB, checks the FLACs
and the copies, and writes the report and the EAC-style log beside the music.

## Audio output: what you get, what you don't

**Output format** is chosen in **Settings → Configure Platterpus… → Output format**: **FLAC** (default),
**WavPack** (`.wv`), **MP3**, **WAV**, **ALAC** (`.m4a`), **AIFF**, **Opus**,
**Vorbis** (`.ogg`) or **AAC** (`.m4a`). Every rip produces FLAC first — the lossless
archival *master* — and for any other choice the GUI **keeps that FLAC** and creates
the selected format alongside it (a quick post-rip transcode via ffmpeg). So you never
lose the lossless master, whatever you pick. **Also make**, under it, adds more formats to the
same rip: ALAC for the computer and Opus for the phone, say, from one read of the disc.

| Format | Lossless? | Tags | Cover art | Use it for |
|--------|-----------|------|-----------|------------|
| **FLAC** (default, recommended) | ✅ (verified bit-perfect) | ✅ | ✅ embedded | The archive. The master copy, always made and always kept. |
| **WavPack** (`.wv`) | ✅ | ✅ | folder `cover.jpg`¹ | A lossless library in a different container |
| **MP3** | ❌ best-quality VBR (~245 kbps) | ✅ | ✅ embedded | Phones, cars, portability |
| **WAV** | ✅ | ⚠ basic only: title, artist, album, track number, year, genre | ❌ | Raw PCM interchange only (the GUI warns) |
| **ALAC** (`.m4a`) | ✅ | common tags² | ✅ embedded | iTunes, Apple Music, iPhones |
| **AIFF** | ✅ | ✅ (ID3) | ✅ embedded | Mac tools that want PCM with tags |
| **Opus** | ❌ 160 kbps VBR (a setting) | ✅ (R128 gain³) | folder `cover.jpg`¹ | The smallest good copy |
| **Vorbis** (`.ogg`) | ❌ quality 6 (a setting) | ✅ (ReplayGain³) | folder `cover.jpg`¹ | Players that read Ogg, not Opus |
| **AAC** (`.m4a`) | ❌ 256 kbps (a setting) | common tags² | ✅ embedded | Apple devices, where ALAC is too big |

¹ The front cover always lands in the album folder as an image file; ffmpeg can't embed
art *inside* a `.wv` (a known limitation — see `docs/archive/mp3-wav-support-2026-06.md`). For embedded
lossless art, FLAC is the choice. The same is true of Opus and Vorbis: ffmpeg's Ogg
writer cannot hold a picture.
² ffmpeg's MP4 writer keeps title, artist, album, album artist, composer, year, genre,
track and disc number; ISRC, the MusicBrainz IDs, ReplayGain and the classical work tags
are lost, and Settings says so. ALAC and AAC share the `.m4a` extension, so one rip makes
one of the two: Settings refuses both together, since one would overwrite the other.
³ A lossy file drops the master's loudness figures, which describe the audio before the
encode; each lossy copy is measured again on itself (Opus in the `R128_*` gains its
specification asks for, MP3 and Vorbis in `REPLAYGAIN_*`).

The flag-by-flag detail below is about how each format is encoded.

*(cyanrip reads through libcdio-paranoia and encodes FLAC through FFmpeg at maximum compression. The proof that a read is right comes afterwards, from AccurateRip and CTDB.)*

### FLAC (default — the lossless archival master)

cyanrip reads each track through libcdio-paranoia at its most careful setting and encodes it to FLAC through FFmpeg at **maximum compression**. Paranoia corrects read errors; it does not prove the result. The proof is the AccurateRip and CTDB check after the rip, and **Verify FLACs** checks each file against its stored MD5. There's no compression-level knob to set: it's already at the top.

Earlier versions listed a greyed-out **"Re-compress FLACs"** toggle in Settings. It could never do anything with cyanrip, so it has been removed. An old settings file that still mentions it loads normally.

For background: **all FLAC compression levels are lossless** — `-0` and `-8` decode to identical audio; only file size (and a little decode CPU) differ. cyanrip's max-compression output is the smallest standard FLAC; whether its audio is bit-perfect is what the AccurateRip and CTDB checks say.

The full FLAC encoder reference is at [xiph.org/flac/documentation_tools_flac.html](https://xiph.org/flac/documentation_tools_flac.html).

### WavPack, MP3, WAV, ALAC, AIFF, Opus, Vorbis and AAC (derived from the FLAC master)

When you pick a non-FLAC format, after each rip the GUI transcodes the FLAC master to
your choice with **ffmpeg**, keeping the FLAC. It runs in the background (never freezes
the window), writes each file atomically, and **never costs you the lossless master** —
if a transcode fails, you still have the FLAC to retry from. Per file:

```bash
# WavPack — lossless, tags carried over (APEv2)
ffmpeg -i <file>.flac -map_metadata 0 -map 0:a -c:a wavpack <file>.wv

# MP3 — best-quality VBR (== lame -V0, ~245 kbps), tags + embedded cover
ffmpeg -i <file>.flac -map_metadata 0 -id3v2_version 3 -c:v copy \
       -c:a libmp3lame -q:a 0 <file>.mp3

# WAV — raw 16-bit PCM; RIFF INFO keeps title, artist, album, track number, year and
# genre, and loses album artist, disc number, the MusicBrainz IDs and cover art
ffmpeg -i <file>.flac -map 0:a -c:a pcm_s16le <file>.wav

# ALAC and AIFF — lossless, tags and the embedded cover
ffmpeg -i <file>.flac -map 0:a -map 0:v? -map_metadata 0 -c:a alac -c:v copy \
       -disposition:v attached_pic -f ipod <file>.m4a
ffmpeg -i <file>.flac -map 0:a -map 0:v? -map_metadata 0 -c:a pcm_s16be -c:v copy \
       -disposition:v attached_pic -write_id3v2 1 -id3v2_version 3 <file>.aiff

# Opus and Vorbis — lossy, every tag but the master's loudness figures (each copy is
# then measured itself); 160k and 6 are the defaults of Opus bitrate and Vorbis quality
ffmpeg -i <file>.flac -map 0:a -map_metadata 0 -c:a libopus -b:a 160k <file>.opus
ffmpeg -i <file>.flac -map 0:a -map_metadata 0 -c:a libvorbis -q:a 6 <file>.ogg

# AAC — lossy, ffmpeg's own encoder at AAC bitrate (256k by default), ALAC's tags and
# the embedded cover
ffmpeg -i <file>.flac -map 0:a -map 0:v? -map_metadata 0 -c:a aac -b:a 256k -c:v copy \
       -disposition:v attached_pic -f ipod <file>.m4a
```

Each derived file is checked against its FLAC once it is written: a lossless one
(WavPack, WAV, ALAC, AIFF) is decoded and its audio compared with the master's sample
for sample, and a lossy one (MP3, Opus, Vorbis, AAC) is decoded whole.

`ffmpeg` is the single encoder dependency for all of them, and it must be on the host's
`PATH`. The setup wizard does not install or export it: cyanrip uses FFmpeg's libraries
inside its container, which gives the host no `ffmpeg` command. Bazzite ships it;
elsewhere install your distribution's package. It is detected through the same
dependency self-management subsystem as everything else — no bespoke install code. MP3
quality is a setting (**MP3 VBR quality**, 0–9); the default, 0, is
[HydrogenAudio's Recommended LAME](https://wiki.hydrogenaudio.org/index.php/LAME)
VBR `-V0` (joint-stereo on), the highest-quality VBR. **Opus bitrate** (64–256 kbps, default
160), **Vorbis quality** (0–10, default 6) and **AAC bitrate** (96–320 kbps, default 256)
are settings too. Design + the full encoder-argument
rationale: [docs/archive/mp3-wav-support-2026-06.md](docs/archive/mp3-wav-support-2026-06.md).

### Compared to EAC's bit-perfect settings

The widely-cited [Perfect CD Ripping to FLAC with Exact Audio Copy guide](https://flemmingss.com/perfect-cd-ripping-to-flac-with-exact-audio-copy/) is the gold standard for archival rips on Windows. The full point-by-point mapping lives **once**, in the [capability & EAC-parity matrix](#capability--eac-parity-matrix) at the top of this README; the per-setting audit is [PLANNING.md KDD-13](PLANNING.md) and the deep-dive is [docs/eac-parity.md](docs/eac-parity.md).

Bit-perfection here is proven the open way — AccurateRip and CTDB CRCs, checkable by anyone against public databases — not by chasing acceptance from private trackers (RED/OPS/Orpheus). That acceptance is a deliberate **non-goal**: it's gated on ripper identity, not audio quality, so no honest partial score exists to chase. See [PLANNING.md KDD-24](PLANNING.md) and [docs/eac-parity.md](docs/eac-parity.md).

### Rip settings at a glance

**Pick a goal first.** The *Goal* at the top of **Settings → Configure Platterpus…**
sets the options marked **◆** in the dialog; changing one of them makes the goal
*Custom*. Every goal keeps the FLAC master, checks every rip against AccurateRip and
CTDB, checks every FLAC, re-reads a track AccurateRip matched on one frame only, and
reads at full speed unless a disc needs slower (`goal_presets.py`).

| Goal | Output | How the tracks are read | Pick it for |
|---|---|---|---|
| **Fast verified** (default, recommended) | FLAC | Once at full speed; a track AccurateRip does not confirm is read again until three reads are identical | Everyday archival rips |
| **Archival exact** | FLAC | Every track read until three reads are identical, as EAC's Test & Copy does; slower | Maximum assurance |
| **Portable** | MP3, made from the verified FLAC, which is kept | As Fast verified | Phones and cars |
| **Custom** | What you set | What you set | Shown when you change a marked option |

**Every setting, and its default.** The defaults are the recommended values: they are
what the project's own rips use. Defaults are read from `config.py`, and ranges from
`settings_validation.py` and `adapters/transcode.py`.

| Setting | Default | What it does |
|---|---|---|
| **Goal** | Fast verified | Snaps the format, verification and effort options to the goal above |
| **Output directory** | `~/Music/rips/` | Where rips land |
| **Naming scheme** | Artist / Album / 01 - Title | Fills the *Track template* (under Advanced) with a common layout; the *Example* line beside it shows the real file name it gives |
| **Output format** | FLAC | FLAC (the lossless master, always produced), WavPack, MP3, WAV, ALAC, AIFF, Opus, Vorbis or AAC |
| **Also make** | none | More formats in the same rip; the disc is read once and each copy is checked against the FLAC |
| **MP3 VBR quality**, **Opus bitrate**, **Vorbis quality**, **AAC bitrate** | 0 (LAME `-V0`), 160 kbps, 6, 256 kbps | Each used only for copies in that format; ranges 0–9, 64–256 kbps, 0–10 and 96–320 kbps |
| **Disc image** | off | Also joins the finished tracks into one FLAC of the whole disc with its cue sheet, beside it, inside it as a tag, or both; made from the track files, never a second read |
| **Pre-emphasis** | on | When a disc has pre-emphasised tracks, also makes a de-emphasised copy to play; the FLAC master keeps the disc's audio as it is |
| **HDCD** | on | Checks the finished tracks for HDCD and records the result in the log and report; the audio is never decoded |
| **Playlist** | off | An M3U playlist beside the tracks, one per format made |
| **Cover art** | embed | Fetches the front cover from the Cover Art Archive and embeds it in the FLACs, saves it next to them, or both; the back cover and booklet images are saved beside the files too (on by default) |
| **Embedded cover art size** | As found | Or scale the embedded copy down to 500–2000 px; the saved cover file keeps the original |
| **Lyrics** | off | When on, each track of a disc MusicBrainz identified is looked up on LRCLIB (lrclib.net, no account) after the rip, and written only on an exact match by title, artist, album and length |
| **Disc ISRC** | on | Tags each track with the ISRC its disc carries, when it carries one, instead of MusicBrainz's; the report records both |
| **EAC-style log** | on | Writes an EAC-compatible log beside each rip, marked as generated by Platterpus, never a signed EAC log |
| **Read offset** | per drive | Shown, not edited here: it is set per drive in the drive-setup wizard, **Settings → Set up drive…** in the menu bar |
| **Max retries** | 5 | cyanrip's `-r`: how often a sector that won't read is retried, **and** the most times a whole track may be read while the next setting looks for identical reads, so keep it above that number (0–100; 0 leaves it to cyanrip's own 10) |
| **Extra matching reads to trust a track** | 2 | cyanrip's `-Z`: rip once at full speed, then re-read *only* the tracks that didn't match AccurateRip until this many further reads match one, so 2 means three identical reads (0–10; 0 is *Off*). See [How ripping works](#how-ripping-works) |
| Also re-read tracks where only one frame matched AccurateRip | on | Such a track is re-ripped like one that did not match at all |
| Read every track twice when AccurateRip can't vouch for the disc | on | For a disc AccurateRip does not have, or a failed lookup, every track is read again and the reads compared; matching reads show the drive gave the same audio twice, not an AccurateRip verification |
| Verify every track with a second read (EAC-style Test & Copy) | off | Runs the matching-reads check on the whole disc, not only on tracks that need it |
| **Read speed** | Adaptive ladder | Full speed, and slower only for a disc with read errors; or a **Fixed speed (×)** you choose (cyanrip's `-S`; *Max* lets the drive pick) |
| **CTDB** | on | Verifies with CTDB after a rip: a second, whole-disc check beside AccurateRip, whose CRC is hardware-validated |
| **CTDB repair** | on | When CTDB shows a track differs from most copies, repairs it from CTDB's recovery data, only once the result is proven; the original is kept beside it |
| **CTDB submission** | off, greyed out | Would send each whole-disc rip AccurateRip verified on every track to CTDB, as EAC's plugin does; nothing is sent in this version (CTDB would keep your IP address, a random ID made once for this install and your drive's name) |
| **Verify FLACs** | on | After a rip, decode-tests each FLAC against its stored MD5 |
| **When a disc goes in** | off | Rip on insert: a disc MusicBrainz knows starts ripping after a 10-second countdown you can cancel (never an unknown disc, never during a rip or a test run) |
| **Move finished rips to** | empty (off) | Once every post-rip check has settled, files the album folder into your library; a name collision lands in a "(2)" sibling, never an overwrite |
| **After rip** | eject off, notification on | Ejects the disc after a successful rip; shows a desktop notification when a rip finishes |
| **Picard integration** | off | Whether *open in Picard* starts ticked in the Rip as unknown album window; it launches nothing on its own |
| **Track template** | the Naming scheme's | Advanced: the folder and file names of a disc MusicBrainz knows; the log and cue go in the same folder, named after the album. Keep `%t`, the track number, in the file name: without it two tracks with the same title would be one file, and such a rip is refused before it starts |
| **Track template (unknown)** | `%A/%d/%t - %n` | Advanced: the same for a disc nobody has listed, filled from the names you type; a blank becomes *Unknown Artist*, *Unknown Album* or *Track 03* |
| **metaflac path** | `metaflac` | Advanced: the `metaflac` the app tags with; leave it for the host-exported command |
| **Overread** | off | Advanced: *Read the disc's outermost samples (overread lead-in/out)*, cyanrip `-O`. Leave it off unless your drive is known to support overreading: on the Pioneer BDR-209D stock cyanrip stalled a rip with it for about 23 minutes, and the fork's bounded read gains nothing there ([above](#overread-on-the-pioneer-bdr-209d)) |
| **Logging** | off | Advanced: debug logging, a verbose log for bug reports |
| **Updates offered** | Stable | Advanced: *Stable*, finished releases only, or *Beta*, pre-releases too: what **Help → Check for updates…** offers |

*(Of the three toggles removed with the previous backend (KDD-18) — force overread, keep-going-on-track-failure, and continue-ripping-CD-Rs — the last two stay gone: cyanrip handles track failures and CD-Rs natively with no equivalent flag. Force overread returned in v0.5.0, rebuilt cyanrip-native as the Overread toggle above.)*

After a rip, the results pane shows an at-a-glance **verification verdict** (green = every track verified against AccurateRip, amber = partial, grey = not in the database) above the per-track table, plus the CTDB result.

### How ripping works

Platterpus rips the disc **once at full speed** and checks every track against AccurateRip. A track that matches the database on that first read is already proven bit-perfect, so it's left alone. Only the tracks that *didn't* match (and, by default, a track where AccurateRip matched only one frame) are then **secure-re-ripped** — re-read until enough reads are identical — *Extra matching reads to trust a track* plus one, so three at the default of 2 (cyanrip's `-Z`, on by default; *Max retries* caps how many reads that may take) — and the better read is kept. So a clean disc is a single fast pass (roughly real-time), and the careful, slow work happens only where it's actually needed. If read errors appear, the disc is also read again more strictly, and from 0.7.144 slower first where the drive obeys.

A track whose reads still disagree used to be read again by itself, up to 16 times. From 0.7.144 Platterpus first asks whether a repair from CTDB would put it right **and** AccurateRip would confirm the result, and only when both say yes does it leave the reads out and make that repair after the rip. On one disc those reads took about 20 minutes a rip and came out right once in 101, while the repair was right all seven times it was needed. The original is kept, each changed sample is listed, and the track is called *repaired*. *Archival exact* still tries for a genuine read first.

The FLAC master is always kept and, unless disabled, decode-verified against its stored MD5; any non-FLAC output is derived from that verified master.

See "EAC bit-perfect parity gaps" in [the TASKS archive](docs/archive/tasks-closed-to-2026-11-16.md) for the history.

## Checking your setup: the pre-built tests

**Tools → Run tests…** runs a test with the real window on screen, holds off sleep while
it runs, and packs everything into one file to send, in `~/Downloads/output-platterpus/bundles/`.
These are the tests most people need; the screen lists every one, and the User Guide's
*What each test is for* gives each one's purpose and when to run it (both read from
`uiscript/prebuilt.py`). *Full acceptance* is the one selected when the screen opens.
The screen asks GitHub as it opens whether a newer Platterpus is out, and says so above
**Run**: the tests come with the app, so an old one runs its own old tests.

| Test | What it does | When to run it |
|---|---|---|
| **Full acceptance** (selected first) | First, for an hour or two, it asks for your other discs in any order and says what it still wants; then every test runs on the disc you started with | Before a release or a handshake close, when you can stay for its first hour or two |
| **New release, short test** | What only a drive can show of what changed: the eject button during a search, a *Force stop*, a rip after it, and the drive's speed | After updating Platterpus or cyanrip, before a Full acceptance run; stay for the first five minutes |
| **Quick check** | One track, graded like the Full acceptance run's rips | Just before a Full acceptance run |
| **Quick acceptance** | The Full acceptance run's quickest sections: does it still work? | After an update, in under ten minutes |
| **Standard acceptance** | The Full acceptance run's sections that say whether a normal rip is right | After a change to how a rip is made, with an hour or two to spare |
| **Full acceptance, one disc** | Every test on the disc you start with, with no disc to change | Overnight when nobody can swap discs; it is not evidence |
| **Unknown-disc acceptance** | The unknown-album path, on a disc MusicBrainz does not know | With such a disc, for example a CD-R of your own |
| **Any drive** | Your drive on any disc AccurateRip knows: what it declares, its offset and cache, a set speed, and three whole-disc rips compared | With a drive that is not the test rig's |
| **Drive setup check** | The drive's read offset, cyanrip's own offset finder, its cache, and whether it reads slower when asked | Once for each new drive, and again after its firmware changes |

Only the whole Full acceptance run counts as evidence toward a version or a handshake
close; every other test says so at the top of its transcript.

---

## Command-line usage (advanced)

Platterpus is a GUI first, but it has a few command-line flags for diagnostics.
**There is no `platterpus` command on your `PATH` unless you installed via `pipx`
(Method B) or ran `dev-setup.sh` (Method C).** If you run the downloaded **AppImage** (the recommended install),
the AppImage *is* the executable — pass the flags to it directly (its launcher
forwards every argument straight to the app):

> **First, check where the AppImage actually is.** If you accepted the first-run
> offer to add Platterpus to your application menu, the app **moved itself** to
> `~/Applications/platterpus-x86_64.AppImage` — it names the new path in the
> dialog that follows, and there is nothing left in your Downloads folder. Every
> `./platterpus-x86_64.AppImage …` command below then becomes
> `~/Applications/platterpus-x86_64.AppImage …`; a `./`-relative command run from
> where you downloaded it will say *No such file or directory*. If you
> declined the offer, the file is still wherever you put it and `./` works from
> that folder. When in doubt: `ls ~/Applications/platterpus-x86_64.AppImage`.

```bash
# Show the version and build fingerprint, then exit
./platterpus-x86_64.AppImage --version

# "Doctor" — a no-CD first-pass check of the ripping environment, then exit
./platterpus-x86_64.AppImage --doctor

# Install or update the ripping stack from the terminal, then exit: the
# Distrobox container, cyanrip, and the pinned Platterpus fork of cyanrip built
# over it. Same steps as Settings → Run setup again…, and idempotent —
# anything already in place reports "already present" and is left alone.
./platterpus-x86_64.AppImage --install-ripper

# Verify an already-ripped album against the CUETools Database (CTDB) and sweep
# the CRC offset to confirm the read offset aligns with the pressing. No CD or
# re-rip needed — it reads the FLACs already on disk.
./platterpus-x86_64.AppImage --ctdb-calibrate "/path/to/Artist/Album/"

# Audit every already-ripped album under a folder and exit. Read-only: no CD,
# no re-rip, nothing modified. Reports, per album, which cyanrip built it,
# whether the ripper said it finished, which disc of a multi-disc set the tags
# came from, what pre-gap provenance was seen, whether the audio files the
# log claims actually have bytes in them, and any audio file the log does not
# account for, such as the partial file a cancelled rip leaves behind. Exits
# non-zero if anything needs attention, so it is usable from a script.
./platterpus-x86_64.AppImage --audit-rips ~/Music/rips/

# Run a batch of UI tests without a person in front of the machine. FILE holds
# one step per line (open a dialog, check what is on screen, take a screenshot,
# run the ripper and assert its exit code); the app opens its test console with
# the file loaded and starts it immediately. The window is real and on screen —
# this is "no person needed", not "no display needed". A failing step is recorded
# and the batch keeps going, so you always come back to a complete transcript.
# The Run tests screen (Tools → Run tests…) has the same thing as a
# saved setting, with an option to run it on every launch.
./platterpus-x86_64.AppImage --run-script ~/my-tests.txt

# Run the unattended hardware-session harness into a folder, then exit. One
# artifact per step, and it never stops on a failure — a failing step is data.
# Covers: both versions, --doctor, the ripper's own -j probe (which a rip never
# sends; its -x cache probe is not run, because it goes on to rip the whole disc),
# pre-gap screening, --audit-rips, an ETA sweep, report sizes, a fresh clone of
# the ripper's source, handshake status and preflight. Send the whole folder.
./platterpus-x86_64.AppImage --rig-session ~/rig-session-output

# The cyanrip seam check on its own. `--rig-session` already runs this, so you
# rarely need it directly — it exists because the cyanrip fork's own script calls
# it, and both write into the same MANIFEST.txt so the two projects' evidence is
# one upload rather than two piles. Read-only: nothing rips or re-encodes.
# Inside a test script the same check is the `rig-check` verb.
./platterpus-x86_64.AppImage --rig-check ~/seam-out \
    --rig-check-album "/path/to/Album" --rig-check-device /dev/sr0

# Compare two rips of the SAME disc track-by-track (which tracks are byte-for-
# byte identical, which differ, and which rip is the better master). Points at
# the .platterpus.json report each rip writes beside the FLACs.
./platterpus-x86_64.AppImage --compare "/path/old/Album.platterpus.json" \
                                        "/path/new/Album.platterpus.json"

# Assemble the best of two rips of the same disc into a new folder — copies, per
# track, whichever rip is the better master. Non-destructive: your two source
# folders are never touched.
./platterpus-x86_64.AppImage --assemble-best-of "/path/BestOf/" \
    "/path/old/Album.platterpus.json" "/path/new/Album.platterpus.json"
```

**When to use `--compare`:** re-ripping a disc you already ripped? Compare the
new report against the old one. Tracks that come back *identical* are rock-solid;
a track whose result *changed* (e.g. an exact AccurateRip match last time,
offset-variant this time) points to a read-stability problem on that track worth
a closer look. The GUI does this automatically after a rip when it finds a prior
rip of the same disc in your library, and shows a one-line summary in the
results pane.

**Path tip for `--ctdb-calibrate`:** a rip folder can contain a look-alike colon
(`∶`, U+2236) where the album title had a `:` — cyanrip substitutes it so the
folder name is filesystem-safe. Don't type a normal `:` (the path won't be
found); let the shell supply the real character — `cd` into the folder and pass
`"$PWD"`, or use tab-completion / a glob (`…/Every\ Breath\ You\ Take*`).

**Keeping cyanrip up to date: the app does it, and you never type a commit.**
Platterpus checks the fork's published releases a few seconds after launch and
again whenever you choose **Help → Check for updates…** in the app. When the build it finds is one
the handshake record in this repository has approved — which includes the common
case of *your ripper isn't the build this Platterpus was verified against* — it
offers **Install it now**, and one click builds and installs it. There is no SHA
to copy and nothing to read first, because taking that build is what makes your
rips report `approved`.

The offer asks one plain question; the record behind it (which handshake round
approved the build, and why it matters) is under **Show Details**.

The launch-time check is **silent unless it has something to offer**, and silent
while no ripper is installed at all, because setup installs the approved build. It looks
at the stable channel by default; tick **Offer beta (pre-release) cyanrip builds**
in **Settings → Change cyanrip build…** to include beta builds.

When the newest published build is one **no round here has verified yet**, the
app tells you, states plainly that every rip made with it would report its ripper
as `unapproved`, and offers it only when it is the build a handshake round is
testing, as **Install it anyway**, which is not the default button.

**When to use `--install-ripper`:** to install another build, use
**Settings → Change cyanrip build…**: it lists the builds built into
Platterpus and the fork's newest published builds. `--install-ripper <commit>` does the
same from a terminal (it is the route a rig script calls), and is the only way to
install **a commit the app does not list**: a mid-round trial build, or going back to
an older one. It prints the pin it is building and the build tag the
finished binary must report, so you can see which ripper you ended up with.

It takes a commit:

```sh
# ~/Applications/… if you let the app add itself to your menu (see the note at
# the top of this section); ./platterpus-x86_64.AppImage if you declined.
~/Applications/platterpus-x86_64.AppImage --install-ripper <commit>
```

Without an argument it builds the pin baked into this Platterpus build. With a
commit it builds that commit through the same steps and checks that the binary
reports `platterpus-fork-g<commit>`. It does not predict the version string for a
commit Platterpus does not pin, and it tells you up front that rips with a
non-pinned build report `ripper handshake approval: unapproved`.

**For a script that wants the channel's newest build rather than a named one**,
pass `latest` (the fork's stable channel) or `latest-beta` (its beta channel) in
place of a commit. Platterpus reads the fork's release manifest, prints which
commit that is, and installs it exactly as `--install-ripper <that commit>` would —
including the note when no closed round has approved it. It is never the default,
and if the manifest cannot be read it installs nothing rather than something else.

If you installed with **`pipx`** (Method B), the same flags work on the
`platterpus` command instead — e.g. `platterpus --doctor`.

---

## Manual setup (for testers and developers)

For testers, developers, and anyone who would rather set up the ripping stack by hand. Most people only need [Installation](#installation) and [Getting started](#getting-started).

### Quickstart for testers / scripted install

Prefer one command? This installs the *host stack* (Distrobox + cyanrip) **and**
the GUI, plus shortcuts:

```bash
curl -fsSL https://raw.githubusercontent.com/rmccann-hub/Platterpus/main/install.sh | bash
```

Prefer to download and run it yourself? Grab `install.sh` from the [Releases page](https://github.com/rmccann-hub/Platterpus/releases/latest), then `bash install.sh`. Useful flags: `--dry-run` (preview), `--no-host` (GUI only, host stack already set up), `--appimage PATH` (use a local AppImage). First run takes ~20–40 min because it builds the container.

Before it installs the AppImage it downloads, the script checks it the way the app
checks an update: against the release's `.sha256`, and against its build attestation
as well when an installed GitHub CLI can check it (`gh` 2.51.0 or later; with an older
`gh` it says only the checksum was checked). A file that fails either check is refused,
and an AppImage you already have is left as it was.

Then, inside the GUI: **Settings → Set up drive…** to calibrate your drive's read offset (one time), insert a CD, and rip. To remove everything later, use the **Uninstall Platterpus** shortcut (or see [Uninstalling](#uninstalling)).

> **Already have cyanrip + Distrobox set up** (e.g. re-installing on the same machine, or installing the GUI on a second box that shares the stack)? Skip the host build and add only the GUI: `curl -fsSL …/install.sh | bash -s -- --no-host` (or `bash install.sh --no-host`).

> Why two pieces under the hood? The GUI can't rip without the host stack — that's by design ([why](PLANNING.md)). `install.sh` sets up both for you; you can still do each step by hand (below).


#### Supported distributions

The one-line installer works on any modern desktop Linux. It auto-detects your package manager to install Distrobox + podman; everything ripping-related runs in a Fedora container, so your host distro only needs Distrobox and a container backend.

| Distro family | Auto-handled by the installer? | Notes |
|---|---|---|
| **Fedora / Bazzite / Silverblue / RHEL / CentOS** | ✅ Fully | Bazzite & Silverblue ship Distrobox + podman already; nothing extra. |
| **Ubuntu / Debian (24.04+)** | ✅ Fully | Installs `podman` too (the `distrobox` package only *recommends* it). |
| **Linux Mint / Pop!_OS / elementary** | ✅ Fully | Ubuntu-based — same path as Ubuntu/Debian. |
| **Arch / Manjaro / EndeavourOS** | ✅ Fully | Installs `distrobox` + `podman` via `pacman`. |
| **openSUSE Leap / Tumbleweed** | ✅ Fully | Installs `distrobox` + `podman` via `zypper`. |
| **Other / older distros** | ⚠️ Fallback | Uses Distrobox's official installer. Make sure `podman` (or `docker`) is present first. |

If the installer can't set up the host stack on your distro, do [the manual steps](#manual-steps) once — they work everywhere and are the source of truth.

The rest of this section is the long form — read it if the quickstart hits a snag or you'd rather do each step by hand.

### Fast path — one command (Steps 1-4 + 7)

[`setup-host.sh`](setup-host.sh) automates the host setup: it installs Distrobox (if needed), creates the `ripping` container, installs cyanrip + flac inside it, exports the binaries to your host, then clones this repo and runs `dev-setup.sh` (venv + editable install + app-menu shortcut).

```bash
# From a fresh clone:
bash setup-host.sh

# …or straight from the web (no clone needed first):
curl -fsSL https://raw.githubusercontent.com/rmccann-hub/Platterpus/main/setup-host.sh | bash
```

Useful flags: `--dry-run` (print every command, change nothing), `--yes` (skip confirmations), `--no-gui` (host stack only). It's idempotent — safe to re-run. It does **not** calibrate your drive (do that in the GUI: **Settings → Set up drive…**) or install Picard. Picard is optional, so the app never asks about it on its own: to install it, choose **Tools → Check dependencies**, which offers a one-click Flatpak install.

Prefer to do it by hand, or the script hit a snag? The manual steps below are the source of truth.

### Manual steps

There are seven steps, one of them optional. Plan on **20-40 minutes** the first time. Once it's done, you don't touch most of it again.

| Step | What | Why |
|------|------|-----|
| 1 | Install Distrobox | Provides an isolated Fedora environment for cyanrip |
| 2 | Create a `ripping` container | Where cyanrip actually lives |
| 3 | Install cyanrip + flac in the container | The tools that do the ripping |
| 4 | Export them to the host | So Platterpus can find them |
| 5 | Set your drive's read offset | One-time calibration for accurate rips |
| 6 | Install MusicBrainz Picard *(optional)* | Manual tag editing for unknown discs |
| 7 | Install Platterpus | This project |

> **If a step doesn't behave as written:** skip to the [Troubleshooting](#troubleshooting) section near the end of this README. The common surprises — "no drives found", `cyanrip: command not found`, HTTPS clone authentication failure — all have entries there.

### Step 1 — Install Distrobox

Distrobox lets you run a different Linux distribution's tools alongside your host system. It's the recommended way to run cyanrip on immutable distros like Bazzite.

> **Distrobox needs a container backend** — `podman` (recommended) or `docker`. Bazzite, Fedora Silverblue, and most atomic distros ship podman already. On **Ubuntu/Debian** it isn't guaranteed, so install it alongside Distrobox (the commands below do this). If `distrobox create` later fails with *"Cannot find a container manager"*, a missing backend is why — `sudo apt install podman` fixes it.

**On Bazzite (already pre-installed):**

```bash
distrobox --version
```

If you see a version, skip to Step 2.

**On Fedora / Fedora Silverblue:**

```bash
sudo dnf install distrobox
```

**On Arch / Manjaro:**

```bash
sudo pacman -S distrobox
```

**On Ubuntu / Debian (24.04+):**

```bash
sudo apt install distrobox podman
```

(Installing `podman` explicitly here is the Ubuntu-specific gotcha — the `distrobox` package only *recommends* it, so on minimal installs it can be absent and `distrobox create` then fails.)

**On Linux Mint / Pop!_OS / elementary OS:**

These are Ubuntu-based, so the Ubuntu command works:

```bash
sudo apt install distrobox podman
```

**On openSUSE Leap / Tumbleweed:**

```bash
sudo zypper install distrobox podman
```

(If your openSUSE version doesn't package `distrobox` yet, follow "older systems" below, and install `podman` with `zypper` first, since Distrobox doesn't bring a container backend with it.)

**On older systems:**

Follow Distrobox's own installation guide, <https://distrobox.it/#installation>, and read any script before you run it as root. Platterpus and `setup-host.sh` don't run Distrobox's installer for you, because piping a script from a moving branch into a root shell runs code nobody has checked.

Verify with `distrobox --version`.

### Step 2 — Create the `ripping` container

Create a Fedora-based container named `ripping`. The brief specifies Fedora 40; later Fedora versions also work — substitute `:41` or `:latest` if you prefer.

```bash
distrobox create --name ripping --image registry.fedoraproject.org/fedora-toolbox:latest
```

Distrobox will prompt to pull the image — type **Y** and press Enter. The download is about 600 MB the first time. Once it finishes:

```bash
distrobox enter ripping
```

You're now inside the container. The prompt should change to show you're in the `ripping` environment. To leave at any time, type `exit`.

> **Why `:latest` and not `:40`?** The brief specifies Fedora 40; newer Fedora releases (42, 43, 44…) also work and ship newer security fixes. `:latest` resolves to whatever's current. Don't pin *below* Fedora 43, though: the cyanrip COPR (`barsnick/non-fed`) only builds for Fedora 43–45 and rawhide (checked 2026-10-07), so an older container would fail the Step 3 `dnf install cyanrip`.

### Step 3 — Install cyanrip and flac

> ### ⚠ READ THIS BEFORE YOU RUN EITHER PATH ON THIS PAGE
>
> **Neither the script nor the manual steps below install the ripper Platterpus
> is verified against.** Both add the `barsnick/non-fed` COPR, which ships
> **stock cyanrip 0.9.3.1**. Platterpus pins one build of its *fork*
> (**Help → About Platterpus** names it in its *Ripper* section, and so does the
> generated map in
> [`DEPENDENCIES.md`](DEPENDENCIES.md#the-full-map-machine-readable-bomcdxjson)),
> and a rip made with any other build is recorded as **`unapproved`** in its rip report
> (`.platterpus.json`). The EAC-compatible export names the build that made it, and
> cyanrip's own log is cyanrip's: Platterpus does not edit it. That is not a warning about
> quality: the audio is still bit-perfect and still AccurateRip-verified. It is
> a provenance fact, and provenance is most of why this project exists.
>
> **The route to the pinned fork is in the app**, and it needs no terminal: the
> first-run wizard offers it, and `--install-ripper` does it on demand —
> see *[Command-line usage (advanced)](#command-line-usage-advanced)* and the
> `--install-ripper` entry there.
> It builds the pinned commit; nothing packaged can, because the fork publishes
> no COPR.
>
> **So use the steps below only to get a working container and `flac`**, or as a
> fallback if the in-app build fails. Then run `--install-ripper` to replace the
> stock binary. Two consequences you would otherwise meet as bugs: stock 0.9.3
> **exits non-zero on `--version`** (the flag table below explains why), so the
> verification command in the next section fails on it; and the banner it prints
> carries no `platterpus-fork` parenthetical, which is the thing that section
> tells you to look for.

> **Easiest path for the container and `flac`:** run [`setup-host.sh`](setup-host.sh) (or the one-line installer above). The manual steps below are only if you're doing it by hand.

Inside the container (your prompt should still show you're in `ripping`):

```bash
# flac provides both the `flac` decoder and `metaflac` (the tag editor).
sudo dnf install flac

# cyanrip isn't packaged by Fedora — add the barsnick COPR (GPG-checked), then install it:
sudo dnf copr enable barsnick/non-fed
sudo dnf install cyanrip

# cd-paranoia measures your drive's cache defeat (optional, but exported in Step 4):
sudo dnf install /usr/bin/cd-paranoia
```

Verify the tools are installed:

```bash
cyanrip --version
metaflac --version
```

On the fork, `cyanrip --version` prints a version followed by a parenthetical that
starts `platterpus-fork-g` and ends with the commit it was built from. The
parenthetical is the part that matters: it names the **fork**, which is the build
Platterpus is verified against — and it is what `approved` versus `unapproved` in
every rip report is keyed on. Help → About Platterpus shows whether the build you
have is the one this release pins.

**If you got here straight from the COPR step above, this command will fail**, and
that is expected rather than a broken install: stock 0.9.3 exits non-zero on
`--version`, and even when it prints a banner there is no `platterpus-fork`
parenthetical in it. Run `--install-ripper` first (see the warning in Step 3), then
come back to this check.

**On the version flag:** no single spelling works on every cyanrip. Measured,
and published in the fork's own provider contract:

| build | `--version` | `-V` | `-v` |
|---|---|---|---|
| stock, before the genopt rewrite (0.9.3) | fails | **works** | fails |
| stock, genopt onward (0.9.4-rc1) | **works** | fails | **works** |
| the Platterpus fork | **works** | **works** | **works** |

`-V` and `--version` are exactly complementary across the stock line, so a probe
that has to cover both needs two attempts by construction. On the fork you
install here, all three work — use `--version`. `metaflac` is part of the `flac`
package.

### Step 4 — Export the binaries to your host

Still inside the container, export the binaries. **Export all four.** The
in-app wizard exports all four; `setup-host.sh` exports the first three. Each one
is load-bearing. **Run `--install-ripper` after this step, not before:** it exports
the fork from `/usr/local/bin/cyanrip`, and whichever export runs last is the binary
Platterpus uses, so the stock export below would otherwise replace the fork:

```bash
distrobox-export --bin /usr/bin/cyanrip       # the ripper
distrobox-export --bin /usr/bin/metaflac      # tag + cover-art writing
distrobox-export --bin /usr/bin/flac          # decodes audio for the CTDB check
distrobox-export --bin /usr/bin/cd-paranoia   # measures your drive's cache defeat
```

This creates wrapper scripts at `~/.local/bin/<name>` on the **host** (not in the container). Those wrappers transparently enter the container when called, so from the host's perspective cyanrip looks like a regular installed program.

Skipping `flac` is the easy mistake: CTDB verification is **on by default** and decodes your audio with the host `flac`, so without it the CTDB check does not run, and the results say so. `cd-paranoia` is optional — without it the cache-defeat verdict stays honestly "(unknown)".

Now leave the container:

```bash
exit
```

You're back on the host. Verify the wrappers work:

```bash
which cyanrip
# → /home/<you>/.local/bin/cyanrip

cyanrip --version
# → cyanrip <version> (platterpus-fork-g<commit>)
#   (`--version`, not `-V`. A stock build prints its own version with no
#    `platterpus-fork` parenthetical.)
```

If `which` returns nothing, your `~/.local/bin` isn't on `$PATH`. Most desktop Linux setups put it there automatically; if yours doesn't, add this to `~/.bashrc` or `~/.zshrc`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Then open a new terminal.

### Step 5 — Set your drive's read offset

Every optical drive reads audio slightly off from where it "should" — by a positive or negative number of samples. For bit-perfect archival rips that match AccurateRip's database, the offset for your drive has to be known so cyanrip can correct for it.

**This is a one-time, in-app step for each drive — there's no terminal command for it.** cyanrip reads no config file of its own; Platterpus saves the offset for that drive, in `~/.config/platterpus/drive_profiles.json`, and passes it to cyanrip at rip time via the `-s` flag. Each drive keeps its own: a drive in the AccurateRip list gets its value on its first rip, and a drive the list does not carry asks to be set up rather than borrowing another drive's. You set it through the **drive-setup wizard**. On a fresh machine it opens by itself when setup finishes, if you answered **Yes** to *Install the ripping tools and set up your drive?*; on a machine whose ripping setup is already in place it is offered once, at the first launch that finds no offset set. It is always on **Settings → Set up drive…**, which gives you three ways to get the value:

- **Automatic, no disc needed** — if Platterpus recognises your drive model, it fills the offset in from the bundled AccurateRip drive-offset list (e.g. `+667` for the Pioneer BDR-209D). Click **Save offset**.
- **Find it from a disc** — with an audio CD that AccurateRip knows in the drive, a drive with no offset from anywhere is searched by itself, or press **Find offset from this disc** (cyanrip's own finder, `-f`, used since 2026-11-25). A found value is saved only when two or more of the disc's tracks agree on it, and it never replaces an offset you typed or one a rip has confirmed. Once the drive has an offset, the same button reads **Check the offset with this disc**.
- **Enter it by hand** — look your drive up in the [AccurateRip offset list](https://www.accuraterip.com/driveoffsets.htm) and type the value into **Read offset (samples):**. Handy if your model isn't recognised, or if you only have CD-Rs.

Whichever way it came, a rip that then verifies against AccurateRip confirms the offset is right for your unit.

> **What about `~/.config/whipper/whipper.conf`?** That file is a leftover from older versions, if it exists at all. Platterpus no longer reads it, and neither does cyanrip — the offset lives only in Platterpus's own per-drive record, set in the drive-setup wizard. There's nothing to create or edit there, and the uninstaller removes it if present.

### Step 6 — Install MusicBrainz Picard *(optional)*

Picard is what you'll use to manually fix tags for discs MusicBrainz doesn't recognize. The GUI installs it as a Flatpak and opens it via `flatpak run`. Picard is optional, so the app never asks about it on its own: choose **Tools → Check dependencies**, which offers a one-click install.

**Already have Picard from your app store?** If Discover, GNOME Software or another app store installed Picard as a Flatpak, Platterpus finds it (it looks in your own Flatpak installation and in the system's), says which one it found, and never offers to install a second copy. The uninstaller never removes a Picard it did not install, and keeps that Picard's settings.

> **Ubuntu/Debian prerequisite:** the GUI installs Picard through **Flatpak**, which isn't installed on Ubuntu by default. Install it once and the GUI's auto-install works as-is afterwards (the GUI's install command points at a `.flatpakref` that adds the Flathub remote for you, so you don't need a separate `flatpak remote-add` step):
>
> ```bash
> sudo apt install flatpak
> ```
>
> Bazzite, Fedora Silverblue, and most KDE/GNOME spins already ship Flatpak. Picard is optional — if you skip it, the GUI simply lists it as "Optional (not installed)" and never nags; you only need it for hand-editing tags on unrecognized discs.

To pre-install Picard yourself rather than letting the GUI do it, run the command the GUI runs:

```bash
flatpak install --user -y https://dl.flathub.org/repo/appstream/org.musicbrainz.Picard.flatpakref
```

It names Flathub by its address rather than as `flathub`, because on Bazzite and other Atomic desktops `flathub` is set up for the whole system, and a `--user` install cannot see it: `flatpak install --user flathub org.musicbrainz.Picard` fails there with *No remote refs found for 'flathub'*. Installing Picard from your app store works too.

Verify:

```bash
flatpak run org.musicbrainz.Picard --version
```

In **Rip → Rip as unknown album…**, tick **Launch MusicBrainz Picard when the rip finishes** to have Platterpus open Picard on the rip folder. The Settings option only decides whether that box starts ticked. When MusicBrainz has no release for the disc, the same window offers **Submit this disc ID to MusicBrainz**, which opens the MusicBrainz page for adding the disc in your browser (you need a MusicBrainz account; nothing is sent until you submit it there).

### Step 7 — Install Platterpus

> **Recommended: Method A (AppImage).** As of v0.1.0 it's published as a downloadable release asset — this is the simplest path for most people. Method B (`pipx install platterpus`) installs from **PyPI**, where the wheel is published automatically on each tagged release via Trusted Publishing (live through the current release). Method C runs the GUI from a source clone and is aimed at developers.

Pick **one** of the methods below.

#### Method A — AppImage (recommended for end users)

Download the latest `platterpus-x86_64.AppImage` from the **[Releases page](https://github.com/rmccann-hub/Platterpus/releases/latest)**, then:

```bash
chmod +x platterpus-x86_64.AppImage
./platterpus-x86_64.AppImage
```

That's it — the AppImage bundles Python, Qt, and the GUI's dependencies, so there's nothing else to install on the GUI side. (You still need the host stack for ripping to work — the first-run wizard sets it up.)

**Menu entry / desktop icon:** you don't need to do anything — on its **first run the AppImage offers to add itself to your applications menu** (and copies its icon), **moving itself to `~/Applications`** so it lives with your other apps instead of staying in Downloads. Say yes. (The old `install-appimage.sh` helper still exists for scripted setups and offers an `--uninstall`, but it's no longer required. [AppImageLauncher](https://github.com/TheAssassin/AppImageLauncher) also works if you prefer.)

**Updates:** use **Help → Check for updates…** — it answers for Platterpus and cyanrip in one reply, with an install button for each that has an update. If a newer Platterpus release exists the app downloads it in the background, verifies it against the release's published checksum and its build attestation (an update that fails either check is not installed), installs it to `~/Applications`, and restarts itself. (Releases also ship a `.zsync` file and the AppImage embeds standard update-information, but [AppImageUpdate](https://github.com/AppImageCommunity/AppImageUpdate) can't use them yet. The update-information asks GitHub for the *latest* release, GitHub leaves pre-releases out of that, and every `v0.*` release is a pre-release, so AppImageUpdate gets an HTTP 404 and updates nothing. Use Check for updates instead.)

> **On a FUSE-less host** (rare on desktop Linux, but some minimal setups): run with `APPIMAGE_EXTRACT_AND_RUN=1 ./platterpus-x86_64.AppImage`, or see [AppImage won't launch](#appimage-wont-launch) in Troubleshooting.

#### Method B — pipx (recommended for technical users)

`pipx` installs Python applications in isolated environments and adds them to your `PATH`.

It needs **Python 3.12 or newer** on your system (`python3 --version`). Bazzite, Fedora, Arch and Ubuntu 24.04 have it; on Debian 12, whose Python is 3.11, use the AppImage (Method A), which brings its own Python.

Install pipx if you don't have it (Bazzite ships with it):

```bash
sudo dnf install pipx     # Fedora / Bazzite
# or
sudo apt install pipx     # Ubuntu / Debian
```

Then install Platterpus:

```bash
pipx install platterpus
```

> The wheel is published to PyPI automatically on each tagged release (via Trusted Publishing), so `pipx install platterpus` is live. To pin a version, `pipx install platterpus==X.Y.Z`. (Install from a local checkout — `git clone …` then `pipx install .` — only when you want unreleased/dev code.)

Run with `platterpus` from any terminal.

#### Method C — From source (for developers)

> The repository is **public**, so no authentication is needed to clone over HTTPS. (If you plan to push changes, set up SSH or `gh auth login` — but for running from source only, a plain clone works.)

Clone and install:

```bash
git clone https://github.com/rmccann-hub/Platterpus.git
cd Platterpus
```

The default `main` branch contains the full source — no branch switch needed.

From here you have two options.

**Option 1 — one-shot setup script (recommended):**

```bash
bash dev-setup.sh
source .venv/bin/activate
platterpus
```

`dev-setup.sh` creates a venv, upgrades pip, and runs `pip install -e .` for you. Run it again later (after `git pull`) to refresh dependencies if anything's been added.

**Option 2 — manual steps (same effect, if you want to see each one):**

```bash
# Create a virtual environment. On Bazzite, Fedora 38+, Ubuntu 24.04+,
# and other distros with PEP 668 enforcement, this is required — a
# plain `pip install` against the system Python will refuse with
# "error: externally-managed-environment".
python3 -m venv .venv
source .venv/bin/activate

# pip in a fresh venv is usually outdated; upgrade before installing
# anything else. Avoids "WARNING: ... newer version of pip available."
pip install --upgrade pip

# Install the package in editable mode. From now on, anything you
# edit in src/platterpus/ is picked up the next time you run the GUI.
pip install -e .

# Run the GUI. The console-script entry point lives in .venv/bin
# (added to PATH by the `activate` line above).
platterpus
```

To re-enter the same environment in a future terminal session:

```bash
cd ~/Platterpus
source .venv/bin/activate
platterpus
```

To leave the venv: `deactivate`.

To build an AppImage from your local checkout, inside the activated venv, install
the build tools at the exact versions the release job uses (checked by hash), then
build:

```bash
python3 -m pip install --require-hashes --only-binary=:all: -r build/locks/release.lock
bash build/build_appimage.sh
```

The resulting `platterpus-x86_64.AppImage` appears at the repo root. See [`build/python-appimage/README.md`](build/python-appimage/README.md) for details.

---

## Troubleshooting

### Start here: what `--doctor` says

`--doctor` (`./platterpus-x86_64.AppImage --doctor`, or `platterpus --doctor`) checks
the ripping setup without a CD and prints one line per check, `[✓]` passed, `[!]` worth
a look, `[✖]` blocks a rip. Each fix below is the one `src/platterpus/preflight.py`
prints for that line.

| If `--doctor` says | Check or do |
|---|---|
| `[✖] Dependencies — … required tool(s) missing` | **Settings → Run setup again…**, or install the missing tools, then run `--doctor` again |
| `[!] Dependencies — check incomplete` | Run it again in a minute: the first check after a restart starts the ripping container, which can be slow |
| `[✖] cyanrip reachable — could not run cyanrip` | The `~/.local/bin/cyanrip` wrapper or the container: see [`cyanrip: command not found`](#cyanrip-command-not-found), then **Settings → Run setup again…** |
| `[!] cyanrip build — … not the Platterpus fork` | Rips still work and are bit-perfect; **Settings → Run setup again…** builds the pinned fork, which the log's archival detail needs |
| `[!] Optical drive detected — no optical drive found` | Connect and power on the drive (no disc is needed for this check), then [no drives found](#no-drives-found-when-launching-the-gui) |
| `[!] Drive access` | **Tools → Diagnose drive access…**, which names the `usermod` command to run when it is a permissions problem |
| `[!] Read offset — no read offset configured` | **Settings → Set up drive…**, once for each drive, and keep *Apply this read offset to every rip* ticked |
| `[✖] Output location` | Pick a different output folder in Settings, or fix its permissions |
| `[!] Container owner` | Close Platterpus and the app or terminal named, run `distrobox stop -Y ripping`, then open Platterpus again |
| `[!] MusicBrainz reachable` | Your network: identified rips need MusicBrainz; unknown-disc rips still work |
| `[!] Cover Art Archive`, `CTDB` or `LRCLIB reachable` | Nothing urgent: rips still succeed without them |

### `pip install` fails with "does not appear to be a Python project"

Make sure you're in the cloned repository directory (where `pyproject.toml` lives) and that the clone completed:

```bash
ls pyproject.toml    # should exist
```

Then re-run `pip install -e .` (or `bash dev-setup.sh`).

### `sudo dnf install gh` fails on Bazzite

Bazzite is an immutable distro — the host filesystem is read-only and `dnf` only works inside containers. Two paths:

- **Use SSH instead** (recommended for one-time auth setup). See Method C in the install instructions above.
- **Or install `gh` system-wide via rpm-ostree:** `rpm-ostree install gh && systemctl reboot`. Requires a reboot. After the reboot, `gh auth login` will work.

### `pip install` fails with "error: externally-managed-environment"

Bazzite, Fedora 38+, Ubuntu 24.04+, and other distros now ship a PEP 668 marker that blocks `pip install` against the system Python. The fix is to install into a virtual environment, which Method C already does for you:

```bash
cd Platterpus
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

If you tried `pip install -e .` without activating a venv first, no harm done — re-run with the venv active and it'll work.

### `git clone` fails with "Password authentication is not supported"

The repository is **public**, so a plain `git clone https://github.com/rmccann-hub/Platterpus.git` needs no authentication. If you only want to *run* the GUI, you don't need to clone at all — use the AppImage from the [Releases page](https://github.com/rmccann-hub/Platterpus/releases/latest) (Method A).

If you plan to **push changes**, GitHub deprecated HTTPS password auth in 2021, so set up auth first — either an SSH key on your account (clone via `git@github.com:…`) or `gh auth login` (web-browser login; stores a token in your git credential helper).

### Where is my drive's read offset stored?

cyanrip uses **no config file** of its own. Platterpus stores each drive's read offset in its own per-drive record, `~/.config/platterpus/drive_profiles.json`, and passes it to cyanrip at rip time (`-s`). Set or change it in the GUI via **Settings → Set up drive…** (a `~/.config/whipper/whipper.conf` left over from older versions is not read by Platterpus or cyanrip; the uninstaller removes it if present.)

### `cyanrip: command not found`

Your `~/.local/bin` isn't on `$PATH`. Add this to `~/.bashrc` or `~/.zshrc`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Open a new terminal. Verify with `which cyanrip`.

### `platterpus: command not found`

There's no `platterpus` command unless you installed via `pipx` (Method B) or ran `dev-setup.sh` (Method C). If
you run the **AppImage**, the AppImage is the executable — invoke it directly,
e.g. `./platterpus-x86_64.AppImage --doctor`. See [Command-line usage](#command-line-usage-advanced).

### "no drives found" when launching the GUI

The drive list comes from the host's `/dev/sr*`, so "(no drives found)" means the host shows no optical drive. Check the drive is connected, then press **Refresh**. **Tools → Diagnose drive access…** checks the device node and its permissions.

If the drive is listed but a disc cannot be read, check the container. Bazzite, Fedora Silverblue, and most modern distros pass optical drives through automatically. If yours doesn't:

```bash
distrobox stop ripping
distrobox enter ripping
# inside the container:
sudo dnf install eudev
```

(Some minimal container bases don't include udev; this restores device-node passthrough.)

You can also confirm the container can see the drive device node from inside it:

```bash
distrobox enter ripping
ls -l /dev/sr*
```

If the device shows up inside the container but a rip still cannot read it, the export wrapper isn't passing through device access. Re-run **Settings → Run setup again…** (or, inside the container, `distrobox-export --bin /usr/local/bin/cyanrip` — the fork's install path).

### "MusicBrainz error: rate limited"

MusicBrainz throttles unidentified queries. The GUI already sets a User-Agent at launch; if you're still hitting limits, you're sharing an IP with a busy network. Wait a minute and try again.

### AppImage won't launch

Most modern Linux distros have FUSE installed, and AppImages run with no extra setup. On Bazzite, no extra steps. If you see "AppImages require FUSE", either install FUSE or extract the AppImage:

```bash
./platterpus-x86_64.AppImage --appimage-extract
./squashfs-root/AppRun
```

### The GUI launches but freezes

If a rip stops making progress, the window shows a stall notice. Press **Cancel**, which keeps the tracks that are finished, and **Force stop** only if it does not stop: with cyanrip `.41` or older that can leave every audio file of the rip empty, and from `.42` it costs the track being worked on. Then eject and try a clean disc. If the window itself stops responding or disappears, start Platterpus again and choose **Help → Report a problem → Copy diagnostics**, which then says what it was doing, or look in the log of problems, `~/.local/state/platterpus/problems.txt`; then [open an issue](https://github.com/rmccann-hub/Platterpus/issues).

### The drive-setup wizard says my drive isn't in AccurateRip

If Platterpus doesn't recognise your drive model (so the offset isn't filled in automatically), look your drive up at [accuraterip.com/driveoffsets.htm](https://www.accuraterip.com/driveoffsets.htm) and enter the value by hand in the wizard's manual-entry field. After a rip, the AccurateRip verdict tells you whether the offset was right — matching tracks confirm it; zero matches (on a disc that's in the database) suggest the offset is wrong.

### "metaflac: command not found" only when ripping

You exported cyanrip but not metaflac. Re-enter the container:

```bash
distrobox enter ripping
distrobox-export --bin /usr/bin/metaflac
exit
```

---

## Updating

### Update Platterpus

- **AppImage:** **Help → Check for updates…** — the app downloads, verifies and installs the new release, then restarts.
- **pipx:** `pipx upgrade platterpus`. From 0.7.143 or older, `pipx reinstall platterpus` is the tidier way: it leaves no parts of the older Qt behind.
- **From source:** `git pull && pip install -e .`

### Update cyanrip or metaflac

- **cyanrip:** **Help → Check for updates…**, or **Change cyanrip build…** to pick one (or `--install-ripper`). This builds the pinned fork; `dnf upgrade` only updates the stock COPR package, which the fork replaces.
- **flac / metaflac:** `distrobox enter ripping -- sudo dnf upgrade flac`

The host-exported wrappers don't change; they always run whatever is currently inside the container.

### Update the container's base Fedora version

```bash
distrobox enter ripping
sudo dnf system-upgrade download --refresh --releasever=44   # stay >= 43: the cyanrip COPR builds for Fedora 43-45 + rawhide
sudo dnf system-upgrade reboot   # inside the container only
```

---

## Uninstalling

**Easiest — no terminal:** open the app and use **Tools → Uninstall Platterpus…**, or click the **Uninstall Platterpus** entry the AppImage adds to your application menu (under System). By default it removes **everything Platterpus created**, so a reinstall starts fresh: the `ripping` container and its Fedora toolbox image (the image only when no other container uses it), the cyanrip/metaflac/flac/cd-paranoia commands in `~/.local/bin` (only the ones Distrobox wrote), menu and desktop shortcuts, the AppImages in `~/Applications` and any interrupted download, the cyanrip source and build cache in `~/.cache/platterpus`, the MusicBrainz Picard Platterpus installed, with its data (its runtime and the flathub remote too, when nothing else uses them; a Picard from your app store is never removed, and its settings are kept), the logs, test runs and files to send in `~/Downloads/output-platterpus` and the log of problems in `~/.local/state/platterpus`, leftovers from older versions, and the app's own settings. Tick boxes keep **settings and measured drive data**, **logs, test runs and bundles**, or **Picard**. Before anything is removed it shows a preview of exactly what will go, and afterwards it checks again and names anything still on disk. If another Platterpus is open, it asks you to close that one first. **Your music is never removed**, nor any folder that holds it. **Kept unless you ask:** Distrobox/podman (offered only when Platterpus installed them). The same uninstaller can be launched from a terminal with `./platterpus-x86_64.AppImage --uninstall` (or `platterpus --uninstall` on a pipx install).

**Only want the space back?** **Tools → Clean up old files…** lists old test runs, files to send and logs, with sizes, and moves the ones you leave ticked to the Trash (temporary files a crash left behind are deleted instead). Set **List** to *Everything Platterpus does not need* for all of them at once. It never lists your music, your settings, the app or what the app still uses, and it says what it left out and why.

**Script alternative** (source checkouts, or if you prefer the terminal): [`uninstall.sh`](uninstall.sh) runs the same uninstaller as the app, reading the same list, and also removes the checkout's `.venv/`. It shows the plan, asks once, then removes. The cloned repo itself is never touched.

```bash
bash uninstall.sh                 # show the plan, ask, then remove everything
bash uninstall.sh --dry-run       # preview only — change nothing
bash uninstall.sh --yes           # no question
bash uninstall.sh --keep-settings --keep-logs --keep-picard   # keep those
bash uninstall.sh --help          # full option list
```

To remove the host stack fully by hand instead:

```bash
distrobox rm ripping            # remove the container
rm -f ~/.local/bin/cyanrip ~/.local/bin/metaflac \
      ~/.local/bin/flac ~/.local/bin/cd-paranoia   # host exports (all four)
rm -f ~/.local/bin/whipper      # leftover from older versions, if present
rm -rf ~/.config/platterpus ~/Downloads/output-platterpus ~/.local/state/platterpus
rm -rf ~/.local/share/platterpus ~/platterpus-rig   # leftovers from older versions, if present
rm -rf ~/.config/whipper        # leftover from older versions, if present
```

Your music at `~/Music/rips/` (or wherever Settings points) is never touched by any of this.

## Where things live

| Path | Contents |
|------|----------|
| `~/.local/bin/cyanrip` | The Distrobox-exported ripper wrapper. Always present. **Don't edit.** |
| `~/.local/bin/metaflac` | The Distrobox-exported tag-editor wrapper. **Don't edit.** |
| `~/.local/bin/whipper` | Leftover from older versions, if present — no longer used; safe to remove. |
| `~/Applications/platterpus-x86_64.AppImage` | The app itself, after menu integration moves it out of Downloads. |
| `~/.config/platterpus/config.toml` | The GUI's own settings (output dir, templates, toggles). The real settings file. Each drive's read offset is in `drive_profiles.json`, below. |
| `~/.config/whipper/whipper.conf` | Leftover from older versions, if present — Platterpus no longer reads it (the offset lives in `drive_profiles.json`, below); the uninstaller removes it. |
| `~/Downloads/output-platterpus/` | **Everything Platterpus makes for you that is not music, in this one folder:** `bundles/` (the files to send when you report a problem), `tests/` (one folder per test run) and `logs/` (copies of the app's logs: check here when something goes sideways). Nothing in it is needed by the app, so you can delete any of it, or all of it, at any time. *Tools → Clean up old files…* clears the old ones. |
| `~/.local/state/platterpus/` | **The logs and histories the app works from,** where Linux programs keep their logs: `log.txt`, `problems.txt` (warnings, errors and crashes alone), the rip times and drive speeds behind its time estimates, and each drive's setup results. If this folder is deleted, what the copies above hold is put back at the next start, and the rest builds again as you use the app. Beside them, each run keeps one small file that a crash writes into; the next start reads it and removes it. |
| `~/.local/share/platterpus/`, `~/platterpus-rig/` | Leftovers from older versions, if present: the log and the tests were there up to and including 0.7.142. The log moves by itself; *Clean up old files…* clears the rest. |
| `~/Music/rips/` *(default)* | Where rips land, under `Artist/Album/`. Configurable in Settings. |
| `…/Artist/Album/` | The rip itself: the FLAC tracks **plus** the sidecars — cyanrip's own `.log` and `.cue`, Platterpus's `<Album>.platterpus.json` report, the optional `<Album> (EAC-compatible).log`, `<Album>.platterpus-securing-pass.txt` and `<log stem>.platterpus-addendum.txt` when a re-read ran, and any saved `cover.<ext>` / `back.<ext>` / `booklet-NN.<ext>` artwork. |
| `~/.config/platterpus/drive_profiles.json` | The per-drive trust ledger (KDD-23): your drive's fingerprint, its read offset and where that value came from, the measured cache-defeat verdict, and whether the drive reads slower when asked. |
| `~/.local/bin/` | The four host-exported wrappers — `cyanrip`, `metaflac`, `flac`, `cd-paranoia` — each of which transparently enters the `ripping` container. |

---

## Testing status and release history

Platterpus installs one approved build of its own fork of cyanrip, and a new build becomes the default only after a *handshake round*: both projects check each other's work and both declare `GO`. Which build that is, and which round approved it, is shown in **Help → About Platterpus** (the *Ripper* section) and in the generated map in [`DEPENDENCIES.md`](DEPENDENCIES.md#the-full-map-machine-readable-bomcdxjson). 0.7.100 is the first release with a full-green hardware acceptance run behind it (2026-10-07), made on 0.6.66 with the fork build `.21`; round 31 approved that pair, and 0.7.103 is the first release that installs `.21` by default, and passed its own full-green run with it on 2026-10-12; 0.7.104 passed one on 2026-10-13 with `.22`, round 32 approved that pair on 2026-10-14, and 0.7.105 is the first release that installs `.22` by default; round 33 approved `.22` again with 0.7.105, on 2026-10-15, from that release's own Full acceptance run of 2026-10-14 (425 passed, none failed; not yet graded in the ledger); round 34 approved the fork's `.23` (upstream cyanrip 0.9.4-rc3) with 0.7.106 on 2026-10-16, from that release's own Full acceptance run (426 passed, none failed; not yet graded in the ledger), and 0.7.107 is the first release that installs `.23` by default; 0.7.108 reads the disc's own ISRC from the fork's `.24`, which round 35 reviewed first, and 0.7.109 also reads the shape the fork's `.25` prints for a code it refuses; 0.7.110 reviewed `.25`, to which round 35 moved and which it approved on 2026-10-20, and stops a CTDB match against a minority entry showing as verified. Each round since has reviewed and approved the fork's next build the same way. This page keeps no running tally, because one goes stale with the next release: your version and the build it installs by default, and any build under test, are named in **Help → About Platterpus** (the *Ripper* section), and every release is on the [releases page](https://github.com/rmccann-hub/Platterpus/releases). 0.8.1 needs a second full-green pass on another machine and distro ([`docs/testing.md` §5B](docs/testing.md)). What changed in each release: [`CHANGELOG.md`](CHANGELOG.md).

---

## Documentation for contributors

Core project documents (in this directory):

- [`CLAUDE.md`](CLAUDE.md) — project rules and conventions (read before contributing); Project operations section has current build/run/test/uninstall commands
- [`PLANNING.md`](PLANNING.md) — architecture, directory tree, per-module responsibilities, keyed design decisions (KDD-01 through KDD-55)
- [`TASKS.md`](TASKS.md) — active task checklist, live work only: the ranked open rows and the R-table first, then every section that still holds an open row, P2 and Out of scope. Closed sections (the original P0, T01-T32, the closed rounds and dated runs) are in [`docs/archive/tasks-closed-to-2026-11-16.md`](docs/archive/tasks-closed-to-2026-11-16.md).
- [`DEPENDENCIES.md`](DEPENDENCIES.md) — pinned versions, last upstream release dates, replacement plans, retirement-review log

Source documents and reference material (in `docs/`):

- [`docs/README.md`](docs/README.md) — index of `docs/` contents, the single-source-of-truth map + rebuild-from-scratch checklist
- [`docs/architecture.md`](docs/architecture.md) — architecture & contributor guide: layered design, patterns & lessons, extension recipes, packaging/release/security (**read before contributing code**)
- [`docs/testing.md`](docs/testing.md) — testing strategy & standards; [`docs/test-plan.md`](docs/test-plan.md) — manual & release testing procedure
- [`docs/platterpus-research-brief-v2.1.md`](docs/platterpus-research-brief-v2.1.md) — the canonical project brief
- [`docs/platterpus-session-start.md`](docs/platterpus-session-start.md) — bootstrap instructions for a fresh Claude Code session (Step 0 = optional research-rerun prompt)
- [`docs/eac-parity.md`](docs/eac-parity.md) — the single home for EAC parity: audio, log fields, tracker acceptance and the logcheckers

Build / dev tooling:

- [`setup-host.sh`](setup-host.sh) — one-command full bootstrap (Distrobox + container + cyanrip + export + clone + dev-setup)
- [`dev-setup.sh`](dev-setup.sh) — one-command post-clone setup (venv + pip + editable install + app-menu shortcut)
- [`uninstall.sh`](uninstall.sh) — tear-down counterpart (use `--help` for options)
- [`build/build_appimage.sh`](build/build_appimage.sh) — produce the AppImage locally
- [`build/make_icon.py`](build/make_icon.py) — regenerate the app icon at every size the AppImage carries
- [`build/python-appimage/README.md`](build/python-appimage/README.md) — AppImage recipe details
- **CI / releases:** `.github/workflows/ci.yml` runs the tests on every push/PR; `.github/workflows/release.yml` builds the AppImage and publishes it to a GitHub Release when a `vX.Y.Z` tag is pushed or the workflow is dispatched with the tag as input — after bumping `__version__` and rolling the `CHANGELOG.md` `[Unreleased]` section (see `CLAUDE.md` → *CI / release*; the build fails if the version and tag disagree). No local build or manual upload.

---

## Reporting a problem

Open an issue at <https://github.com/rmccann-hub/Platterpus/issues/new>. In the app,
**Help → Report a problem** gathers what to send, with your home folder and this
computer's name taken out.

**A problem with the Platterpus fork of cyanrip is reported here too**, whether you
ran it through Platterpus or by itself; the fork's own repository takes no issues. Say
what `cyanrip --version` prints, and attach the rip's log if there is one; that log can
show your home folder's name. A problem with the stock cyanrip belongs to
[its own project](https://github.com/cyanreg/cyanrip/issues).

---

## Security

Report a security issue privately, through the repository's **Security** tab → **Report a vulnerability**, not in a public issue. [`SECURITY.md`](SECURITY.md) has the full policy: how to report, which versions are supported, and the hardening items being tracked.

---

## License

[**GPL-3.0-only**](LICENSE). Chosen to align with the free-software CD-ripping ecosystem this builds on (cyanrip, cdparanoia, CUETools) and to keep the tool and any forks open. cyanrip and other GPL tools are invoked as separate processes (not linked), and PySide6 is used under its LGPL-3 option — so the combined work is cleanly GPL-3.0.

See [PLANNING.md KDD-10](PLANNING.md) for the rationale.

Copyright (C) 2026 rmccann-hub.

Platterpus is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, version 3 only. It is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
FITNESS FOR A PARTICULAR PURPOSE. See [LICENSE](LICENSE) for the full terms.

---

*Last updated for Platterpus v0.7.143.*
