"""User-facing help text (Help → User Guide) plus shared project metadata.

This lives as a module-level string rather than a packaged data file on
purpose: it is then available identically from a source checkout, a `pipx`
install, and the single-file AppImage with zero package-data/MANIFEST wiring
(this project has been bitten by AppImage packaging gaps before — see the
CA-cert and recipe-bug notes in CLAUDE.md). To edit the guide, edit the string
below; the Help dialog renders it as Markdown.
"""

from __future__ import annotations

# Project metadata, also shown in the About dialog.
REPO_URL: str = "https://github.com/rmccann-hub/Platterpus"
ISSUES_URL: str = f"{REPO_URL}/issues"
LICENSE_NAME: str = "GPL-3.0-only"
TAGLINE: str = "EAC-equivalent archival-quality audio-CD ripping for Linux."

#: What an error box tells a person to do next, after naming the log (gap G32,
#: TASKS R304): copy the diagnostics, then open an issue. One sentence, shared by
#: every box that ends on the log, so none of them stops at "see the log".
REPORT_NEXT_STEP: str = (
    "To report it: choose Help → Report a problem → Copy diagnostics, then open an issue at "
    f"{ISSUES_URL} and paste what was copied."
)

#: Where a person sends a test bundle or a report bundle: the owner's decision of
#: 2026-12-09 (Q4, option (a); TASKS R294, gap G21). A new issue with the file
#: attached, or, when GitHub refuses a file that large, a file-share link pasted
#: in the issue instead. No size is named: GitHub's limit is its own to change,
#: and "if GitHub says it is too large" stays true when it does. One sentence,
#: shared by every place that says a bundle was made (`send_folder`, the rip
#: pane, Run tests) and held to the Guide by `tests/test_send_folder.py`.
NEW_ISSUE_URL: str = f"{ISSUES_URL}/new"
WHERE_TO_SEND: str = (
    f"To send it, open a new issue at {NEW_ISSUE_URL}, say what you ran or what "
    "went wrong, and attach the file. If GitHub says the file is too large to "
    "attach, put it on any file-sharing service and paste its link in the issue "
    "instead."
)

#: The token every command example in the guide uses in place of a hardcoded
#: program name. Substituted at render time by :func:`user_guide` — see there for
#: why a literal ``platterpus`` was a real, operator-blocking bug and not a
#: cosmetic one. Chosen to be visibly not-a-command so a reader of the raw string
#: cannot mistake it for one; the guide's only other braces are
#: :data:`TESTS_TOKEN`'s, and the substitution is a plain ``str.replace`` rather
#: than ``.format`` so that adding some later cannot turn the whole guide into a
#: formatting error.
INVOCATION_TOKEN: str = "{cmd}"

#: Where the list of pre-built tests goes in the guide, one line per test, built
#: at render time by :func:`prebuilt_test_lines` from `uiscript/prebuilt.py`'s
#: own words (TASKS R290, gap G17). Written out by hand, the list described five
#: of the twenty-two tests and fell behind each time a test was added.
TESTS_TOKEN: str = "{tests}"

# The user guide, rendered as Markdown by HelpDialog. Keep it task-oriented and
# in step with the actual UI — when a feature changes, update the relevant
# section here too. Command examples use INVOCATION_TOKEN, never a literal
# program name: render with `user_guide()`, not this constant.
USER_GUIDE: str = """\
# Platterpus — User Guide

A friendly front-end for the **cyanrip** CD-ripping tool. It rips audio CDs at
archival quality (EAC-equivalent), naming and tagging tracks from
**MusicBrainz** and verifying the result against AccurateRip and CTDB. Every rip
produces a lossless **FLAC** master; you can also have **WavPack**, **MP3**,
**WAV**, **ALAC**, **AIFF**, **Opus**, **Vorbis** or **AAC** derived from it (see
*Output format* in Settings).

**New here?** **Help → Getting started…** walks through a first rip, step by step.

## Ripping a CD — the basics

1. **Insert an audio CD** and pick your drive in the drive selector.
2. The GUI looks the disc up on MusicBrainz and fills in the album, artist, and
   track list. If several releases match, choose the right one.
3. Check or edit the album/artist/track fields — your edits are written to the
   FLAC tags.
4. **Choose which tracks to rip** (optional). Every track is ticked in the
   **Rip?** column by default — untick any you don't want. Or right-click one or
   more highlighted rows for **Rip only these** / include / exclude. Start rips
   whatever's ticked (all ticked = the whole disc).
5. Click **Start rip** (or **Rip → Start rip**, or **Ctrl+R**). One progress
   bar shows the whole rip and its time left, such as "About 25 min left (finishes
   about 9:40 PM)" (before the rip starts, a range, such as "About 2–3 h left
   (finishes about 9:40–10:40 PM)"), the status line the current step and its time,
   and the track list follows the rip row by row. The time is written the way your
   system writes it. The ripper's own output is on the **Live log** tab.
6. When it finishes, the status line reports a fidelity verdict, the verification
   banner appears (see below), and the track list gains a **Verified** column
   with each track's result. Files land under your output folder (see
   Settings).

The disc's MusicBrainz and CDDB IDs, the last rip's AccurateRip summary and what
was measured about the drive (its audio cache, and whether it reads slower when
asked) are folded into **Disc details** above the album fields (Alt+A opens it);
a **⚠** on it means one of those rows holds a warning.
Some discs also carry a **catalogue number**, 13 digits stored on the disc itself
and usually the barcode on its case. When yours has one, it is there too; most
discs have none, and then there is no such row.

**The front cover** shows at the right of that panel as soon as the release
loads. The **Cover art** line says where it came from (the Cover Art Archive and
which MusicBrainz release, or your own file) or why there is none, and what the
rip will do with it. Press the cover to see it larger, in a window you can keep
beside the app while you compare it with the CD. **Set cover art from file…**
beside the line uses an image of your own, and the cover shows it at once.

**Every tag a rip will write**: right-click the track list and choose **Show the
tags…** (the tracks you highlighted, or all of them), or right-click the panel
and choose **Show every tag…** for the whole disc. The view lists the tags from
the release as you edited it, by the names the files carry, and names the ones
the ripper adds itself. After a rip of the disc it also lists every tag in each
file, read back from the file itself, so a tag that did not make it into the
file shows by its absence. **Copy all** copies the lot.

**Classical music**: when MusicBrainz says a track performs a work, the track
gets that work and its composers as tags (**WORK**, **COMPOSER**), and when the
work is a numbered movement of a larger one, the movement's name, number and
count too (**MOVEMENTNAME**, **MOVEMENT**, **MOVEMENTTOTAL**), named as MusicBrainz
Picard names them, so a player that groups by work can. Only what MusicBrainz
states is written; a track it says nothing about gets none of them.

## Understanding the results — is my rip trustworthy?

After a rip, a bold **verification banner** tells you at a glance whether the
rip can be trusted. It stays put — it is never scrolled away or tucked behind a
tab, so the answer to "is this rip good?" is always on screen. When CTDB has
answered too, the line under the banner says **which check decides, and why**:
AccurateRip for a track it rejects (a CTDB match does not clear it), CTDB for a
track a CTDB repair replaced and a fresh CTDB check confirmed, and a note where
CTDB questions a track AccurateRip found nothing wrong with.

Each track's result is in the track list: **Status** (✓ Done, ⚠ Wrong
(AccurateRip) for a track AccurateRip contradicts, ⚠ Unreadable on this drive
for a track no re-read could secure, where the drive kept failing to read it, or
⚠ May be out of place for a track the ripper may have shifted slightly after a bad
spot earlier on the disc: rip that track again by itself to settle it) and
**Verified** (✓ 200 matching rips, ⚠ Mismatch, ⓘ Not in database, or ✓ CTDB
where only CTDB has an answer). Point at a cell for the detail: an unreadable
track's lists every read, its checksum and time, and the skips cdparanoia
counted. Another drive, or a clean disc, may read it. Right-click a column heading and choose
**Show AccurateRip and CRC columns** for the AccurateRip v1 and v2 results and
each track's EAC CRC, the view an EAC user knows.

Below the banner, two tabs hold the rest:

- **Details** — the CTDB result, any CTDB repair, and album loudness. When there
  is something in here worth reading, the tab label itself shows a **⚠** so you
  don't have to go looking.
- **Live log** — the ripper's own output.

Alt+D / Alt+L switch between them, as do the arrow keys once the tab strip has
focus.

- 🟢 **Green — "Bit-perfect: all N tracks verified against AccurateRip"** —
  every track's audio matches the shared AccurateRip database. This is the
  archival gold standard: other people's rips of the same disc produced the
  exact same audio.
- 🟡 **Amber — "M of N tracks verified"** — some tracks matched and some didn't.
  When some tracks matched, the disc is in AccurateRip, so the banner names each
  track that differs from AccurateRip's entry: most likely a misread this time.
  Check the per-track table and consider re-ripping (the **Extra matching reads
  to trust a track** setting helps marginal discs). If AccurateRip has an entry for
  the disc and *no* track matched it, the banner is amber too: a wrong read
  offset or misreads look like that.
- ⚪ **Grey — "no tracks matched the database"** — normal for a disc nobody has
  submitted (a home-burned CD-R, or an obscure pressing). It does *not*
  automatically mean a bad rip — AccurateRip simply has nothing to compare
  against. But the per-track **Copy CRC** only shows the FLAC losslessly encodes
  what was read; it does *not* prove the read itself was correct or the read
  offset right, so the audio isn't independently verified here.

A track counts as "verified" only when AccurateRip reports a **confidence of 1
or more** (how many submitted rips share its checksum) — the app never calls a
track verified on a guess. If you enabled **Verify with CTDB**, its result
appears on the **Details** tab, marked the same way by symbol and text: a CTDB
match shows green — verified, because our CTDB checksum has been
confirmed correct on real hardware.
It checks the whole disc at every alignment CTDB accepts (±5,879 samples, so a
pressing that sits a little early or late still matches), and then each track
against CTDB's per-track checksums, naming any track that differs.
AccurateRip stays the primary proof. No match shows grey: it means our audio
differs from every entry CTDB holds for the disc, which could be our read or
theirs; the per-track line says which tracks.

Alongside the rip, two records are saved next to your music: the ripper's
human-readable **`.log`**, and a **`.platterpus.json`** report with the same
results in a machine-readable form (per-track CRCs, AccurateRip/CTDB outcomes,
the verdict) — handy for scripting, re-verifying later, or attaching to a report.
The ripper also writes a **`.cue`** sheet (the disc's track and index map); when
one is present, a **View cue** button opens it beside **View log** and **View
report**. **Open rip folder** opens the album's folder in your file manager, and
**Report bundle** packs the rip's log, report and the app's log into one file to
attach when you ask for help. To tell us about your drive itself, **Help → Report a problem → Report this drive** copies a short drive report (no serial numbers or names) for
you to paste, and shows it with a chart of the drive's read-speed cap, probe by probe, run by run, with each change, restart and disc marked.

## What the trickier results mean

- **"One frame only" / "partially accurate"** (a `~` in the table, and an amber
  verdict): the track as a whole matched no AccurateRip submission, but **one
  frame** of it did — frame 450, 1/75 of a second, six seconds in. In cyanrip's
  own log it is the `AccurateRip 450` line (`Accurip 450` from older builds). It
  verifies that one frame and nothing else: the rest of the track may hold a
  read error, or audio that differs from every submission, and the check cannot
  tell which. (Older versions of this guide said such a track was usually fine.
  That was wrong: on one test disc it held wrong audio.) Platterpus re-reads
  these tracks until three reads are identical (the default; Settings → Configure
  Platterpus… → *Extra matching reads to trust a track* sets how many), and if a re-rip gives a different
  checksum, the track has a read problem (see re-rip comparison below).
- **"Track(s) N needed heavy re-reading"** (an amber footnote): the drive had to
  re-read those tracks a lot (or a secure re-read never settled on one answer).
  Even if they matched AccurateRip, that's the earliest sign a track might not be
  reproducible — worth a re-rip to confirm. *(This only fires when the ripper
  itself re-read; a disc that quietly reads one wrong-but-consistent answer per
  pass won't trip it — that's what the re-rip comparison is for.)*
- **AccurateRip says "mostly accurate" but CTDB says "no match"** — this is *not*
  a contradiction. CTDB folds the whole disc into one checksum, so if even a
  couple of tracks match no AccurateRip submission as a whole (including tracks
  where only one frame matched) the whole-disc CRC can't match either. The app spells this out in a line under the CTDB result. AccurateRip is
  the per-track authority.

## Comparing a re-rip against the last one

Because each `.platterpus.json` records every track's checksum, you can compare
two rips of the *same disc* and see exactly what changed — the app can't do this
from memory, but the reports remember it. From a terminal, run **this** copy of
Platterpus:

    {cmd} --compare previous.platterpus.json later.platterpus.json

It prints a track-by-track table: which tracks are byte-for-byte identical, which
differ, and — for the ones that differ — **which rip is the better master** (an
exact AccurateRip match beats one where only one frame matched). This is how you catch a
track that quietly regressed on a re-rip even though nothing looked wrong.

If a re-rip wins on some tracks and loses on others, assemble the best of both
into a new folder (non-destructive — your originals are untouched):

    {cmd} --assemble-best-of BestOf/ rip1.platterpus.json rip2.platterpus.json

## Unknown discs

If MusicBrainz does not match the disc by its ID, it may still have the
release. **Rip → Find the release by hand…** (also on the disc panel's
right-click menu) searches MusicBrainz three ways: **By words** (artist,
album, or both), **By link** (paste the address of the release's MusicBrainz
page, or its ID), or **By barcode** (the 12 or 13 digits under the bars on the
case; a mistyped digit is caught by its check digit). Each release found says
in its **Fit with this disc** column how its track count and track lengths
compare with your disc: ✓ fits, ⚠ close or does not fit (another pressing,
perhaps), ⓘ not checked yet. **Use this release** loads it into the track list
as a match would, every cell still editable; one that does not fit asks first,
and the disc panel keeps saying so. The rip report records how the release was
found.

If MusicBrainz has no match at all (or you're offline), rip it anyway with
**Rip → Rip as unknown album…**, which fills the track list with placeholders
you can edit; the folder is named from the album artist/title you type.

When MusicBrainz answered that it has no release for the disc, that window also
offers **Submit this disc ID to MusicBrainz**. It opens their website in your
browser with the disc's ID and track layout filled in, where you can add the ID to
the album if they already list it, or add the album, so the disc is recognised the
next time. It needs an account there, and nothing is sent until you submit it. Leave
out a disc you made yourself, as MusicBrainz asks. You can still rip either way.

## Stopping a rip

- **Cancel** stops the current rip. Because the reader runs inside the
  container, the drive can take a moment to spin down.
- **Stop this track** (beside Cancel, Alt+K) gives up on the one track being
  read and goes on to the next, the way EAC lets you skip a track that will not
  read. If cyanrip has read the track whole at least once, it keeps one of those
  reads and says which (*Done; (stopped on request …; kept …)*); if not, the
  track is not ripped and the log says *Track N not read whole: stopped on
  request*. Either way it is your choice, not an error and not a fault of the
  drive, and Platterpus does not read that track again in this rip. cyanrip
  checks for the request about once a second, but a read the drive is still
  retrying finishes first, so on a badly damaged track it can take a while. It
  needs cyanrip `.39` or later; with an older build the button is greyed out and
  its tooltip says why.
- If the drive keeps spinning, **Force stop** (it appears beside Cancel once Cancel is
  pressed) ejects and kills the reader; after about two minutes the GUI asks only the cancelled rip's own reader to stop.
- **Cancel keeps the tracks that are finished. What Force stop costs depends on your
  cyanrip**, and the app says which it is before you press it. **Help → About
  Platterpus** shows the build you have.
  - **Up to `.41`, Force stop can lose them all.** That cyanrip writes the audio files at
    the very end of the rip, because an album's ReplayGain is known only then. After
    **Cancel** it still writes the tracks it has finished, unless the drive is stuck in
    one read for more than about two minutes and cyanrip has to be stopped there. After
    **Force stop**, a crash or a power cut it cannot, and every file of that rip can be
    empty (0 bytes), also of a track the log calls complete. That is not a damaged disc:
    rip it again.
  - **From `.42`, the finished tracks stay.** Each file is written when its track is
    done. After a Force stop they lack only the album's ReplayGain, and the last file
    may not be whole.
- To learn exactly which files of a stopped rip are affected, run
  **`--audit-rips`** (below).
- **A disc *scan* can get stuck too** (a slow drive's table-of-contents read
  holding the drive). **Force stop** is available during a scan as well — it
  frees the drive without ejecting, so the disc stays in for a **Rescan disc**.
  A scan that times out frees the drive on its own. Freeing stops only what holds
  that drive, never Platterpus itself or a drive check it started, and the log
  names each process it stopped.

## Settings (Settings → Configure Platterpus…)

Settings has **OK**, **Apply**, **Cancel** and **Restore Defaults**. *Apply* saves
what you changed and keeps the window open; *Cancel* then throws away only what
you changed after the last Apply; *Restore Defaults* puts every control in the
window back to its shipped value and saves nothing until you press OK or Apply.

Settings holds the options that shape a rip. The few that steer something else
live beside that thing instead, so each has exactly one place to change it: the
read offset in *Set up drive…*, the cyanrip channel in *Change cyanrip build…*,
and the start-up test script on the *Run tests…* screen.

The *Goal* sits at the top, and the options are on four tabs under it, each
opening with one line saying what it is for: *Output* (where rips go, what they
are called, what each holds), *Accuracy* (how the disc is read and checked),
*After a rip* (what happens once it is read) and *Advanced* (the raw naming
templates, the `metaflac` path, Overread, debug logging and which Platterpus
updates are offered, which most people never change). A tab whose title ends in **◆** holds options the Goal sets. If
OK refuses a value, the tab that holds it comes to the front with the field
ready to fix. The *Read offset* row on the Accuracy tab
shows the selected drive's offset and where to change it, **Settings → Set up
drive…** in the menu bar; with no drive selected it says to pick one first, in
the main window. A **◆** before
a row means the *Goal* sets it. The line under the Goal explains the mark, and
once you change a marked row it says *Custom* and which options differ from the
nearest goal, for example "Output format differs from Fast verified".

- **Goal** — pick what you want the rip to be and the format/verification/quality
  options snap to good values for it: *Fast verified* (lossless, fully verified
  — the recommended default), *Archival exact* (the same checks, with every
  track read again until three reads are identical, EAC's Test & Copy; slower), or *Portable* (an MP3 copy for phones). You can still
  tweak any individual option below — that switches the Goal to *Custom*.
- **Output format** — *FLAC* (the lossless archival master, always produced),
  *WavPack* (also lossless, with tags), *MP3* (best-quality VBR for phones), or
  *WAV* (raw PCM — basic tags only: title, artist, album, track number, year and
  genre; no album artist and no cover art), *ALAC* (Apple's lossless, for iTunes
  and iPhones: the common tags and the cover, but not ISRC, the MusicBrainz IDs or
  ReplayGain), *AIFF* (lossless PCM with every tag and the cover), *Opus* or
  *Vorbis* (small lossy copies with every tag; their cover is the image beside
  the files, and their ReplayGain is measured on the copy itself, as an MP3's
  is), or *AAC* (a lossy `.m4a` for Apple devices: the common tags and the cover,
  as ALAC keeps them). ALAC and AAC both make `.m4a` files, so a rip makes one of
  the two, never both. A line under the box says what the chosen format
  cannot keep. Non-FLAC formats are derived from the FLAC master, which is always
  kept, so you never lose the archival copy, and each one is checked against it.
  ffmpeg's encoders make them, Opus, Vorbis and AAC at the settings below.
- **Opus bitrate** and **Vorbis quality** — the encoder settings for Opus and
  Vorbis copies, live while that format is made (as the Output format or under
  *Also make*): Opus from 64 to 256 kbps (160, the default, is a generous
  listening copy), Vorbis from 0 (smallest) to 10 (best; 6, the default, is
  about 192 kbps).
- **AAC bitrate** — the encoder setting for AAC copies, live while AAC is made:
  96 to 320 kbps (256, the default, is the rate music stores sell AAC at).
- **Also make** — tick more formats to make in the same rip, beside the Output
  format: for example ALAC for the computer and Opus for the phone. The disc is
  read once; each ticked format is made from the FLAC master afterwards and
  checked against it like the Output format's copy, and each takes its own disk
  space. The Output format's own box is greyed out (it is made already), and a
  line under the boxes says what any ticked format cannot keep. None are ticked
  by default.
- **Playlist** — *Write an M3U playlist beside the tracks*: after the rip, a
  playlist of the album's tracks in order, named after the album folder, so a
  player can open the album as one item; and one for each other format the rip
  made (named with the format, so an MP3 player gets the MP3 list). Off by
  default, because music libraries import each playlist as one of their own.
- **MP3 VBR quality** — only when the output format is MP3: 0 is best quality
  (~245 kbps, the recommended default) and 9 is the smallest files. It has no
  effect on the FLAC master, which is always lossless.
- **Output directory** and **Naming scheme** — the folder rips go to, and how
  their folders and files are named. Each scheme names the layout it gives (the
  recommended one is Artist/Album/01 - Title), and the **Example** line below it
  shows a real file name. Editing the file-name templates by hand (separate ones
  for known and unknown discs) switches the scheme to *Custom*.
- **Move finished rips to** — optional library folder. When set, a successful
  rip's album folder is moved there automatically — but only once every
  post-rip check has finished (tagging, cover art, verification, checksums),
  so your library only ever receives finished, verified rips. If a folder
  with the same name already exists, the new rip lands beside it as
  "… (2)" — nothing is ever overwritten. Leave empty to keep rips in the
  output folder.
- **Cover art** — off, embedded, or saved as a file. The app fetches the front
  cover from the Cover Art Archive while the disc is read, and embeds/saves
  it after the rip. Tick **Also save back cover and booklet images** to pull
  down the extra artwork the Archive holds for the release and save it beside
  the album. If the connection fails, the app asks up to three times over a few
  seconds, and again after the rip; the log line and the rip report say how
  often. If there was still no answer, a line under the finished rip says so,
  with a **Get the cover** button: use it before you start another rip.
  If the cover cannot be fetched or added, none of your files is changed.
  When the Archive has nothing for a release, or has the wrong sleeve,
  right-click the disc details above the track list and choose
  **Set cover art from file…** to point at your own image instead.
- **Embedded cover art size** — *As found* by default. Pick a size (500 to
  2000 pixels) and a larger cover is scaled down, keeping its shape, for the
  copy inside each track only, for players and car stereos that show nothing
  for a very large picture. The cover file saved beside the tracks always keeps
  the full-size original, and the rip report says when the embedded copy was
  resized.
- **Lyrics** — off by default. Tick
  **Look up each track's lyrics on LRCLIB (exact matches only)** and, after a rip
  of a disc MusicBrainz identified, each track's title, artist, album and length
  are sent to LRCLIB (lrclib.net, a free lyrics database, no account). Words are
  written into the track only when LRCLIB's record matches all four exactly (its
  length within two seconds), with timed lyrics too where it has them; a near
  match writes nothing. The log says, track by track, what was found. The MP3,
  Opus, Vorbis, ALAC and AAC copies carry them; WAV cannot. Right-click a track
  and choose **Show the tags…** to read them after the rip.
- **Disc image** — off by default. Also joins the finished tracks into one FLAC
  of the whole disc, with its cue sheet beside it, inside it, or both, in a
  *Disc image* folder; checked sample for sample against the tracks, which stay.
- **Pre-emphasis** — on by default: a disc mastered with pre-emphasis also gets a
  *De-emphasised* copy to play; the FLACs keep the disc's audio. **HDCD** — on
  by default: each rip says whether the disc carries HDCD, never decoding it.
- **Max retries** — the ripper's retry ceiling (cyanrip's `-r`). It limits two
  things: how often a sector that won't read is retried, and how many times a
  whole track may be read while the secure re-read (below) looks for identical
  reads. So it must be **more than** *Extra matching reads to trust a track*: at
  the default 5, with 2 there, a track may be read up to five times to find three
  identical reads, so two reads can disagree and it can still be verified. At 3,
  one bad read leaves it unverified. 0 leaves it to cyanrip's own default of 10.
  Time bounds it too, on every pass that re-reads: no new read of a track starts
  once its reads took five times its length (or twice its first read, if longer),
  where your cyanrip build takes a time limit; a read under way always finishes.
- **Read speed** — how fast to read the disc. *Adaptive ladder* (the default)
  reads at full speed and only slows down for a disc that needs it; you can
  instead set a **Fixed speed** cap. A slower read sometimes helps a scratched
  disc, at the cost of time. (Some drives — including the Pioneer BDR-209D —
  take the request and read on as fast as before; that's harmless. *Set up
  drive* finds out once whether yours is one of them, and the ladder then goes
  straight to stricter re-reads instead: see *Drive setup* below.)
- **Overread** — read the disc's very first/last samples from the
  lead-in/lead-out instead of writing them as silence (they sit there once the
  read offset is applied). **Off by default** — that matches how this app's
  EAC parity baseline was ripped, and only some drives can overread; an
  unsupported drive may freeze on it, so turn it on only if you know your
  drive supports overreading.
- **Disc ISRC** — tag each track with the ISRC (the recording's international
  code) read from the disc itself, where the disc carries one and your cyanrip
  build can read it; otherwise the track keeps MusicBrainz's. **On by
  default.** Either way the rip report records both values, and says when the
  disc and MusicBrainz disagree.
- **Extra matching reads to trust a track** — Platterpus rips the disc once at
  full speed, then re-reads *only* the tracks that didn't match AccurateRip until
  this many further reads match one read — so at 2, **three identical reads** in
  all. A shaky track converges on a stable, repeatable read (which then has a
  better chance of matching AccurateRip) while a clean disc stays a single fast
  pass. It's **on by default** (2) — raise it for a badly scratched disc (and keep
  *Max retries* above it), or set it to *Off* to accept the first read even when a
  track can't be verified.
- **Also re-read tracks where only one frame matched AccurateRip** — **on by
  default.** That match (the `~` in the results, "partially accurate") checks
  only **one frame** of the track, so it does **not** prove the read is right:
  the same track has matched that way on two rips with different audio, and a
  wrong read has passed it. With this on, those tracks get the same secure
  re-read as an AccurateRip miss (above), so an unstable one settles on a
  stable, repeatable result. It costs extra time on discs where it happens;
  untick it to accept the match on the first read instead.
- **Read every track twice when AccurateRip can't vouch for the disc** — **on by
  default.** A burned CD-R, an obscure pressing, or a rip while AccurateRip can't
  be reached has nothing outside your drive to check it against, and a single
  read can come back wrong without any error. With this on, every track of such a
  disc is read again and the reads are compared. When they all agree the result
  says **"Reads agree"**, which means your drive gave the same audio each time.
  It is not an AccurateRip verification: a drive can misread a scratch the same
  way twice. If `cyanrip` also counted read errors, the result turns amber and
  asks you to listen to the tracks. It takes at least twice as long on such a disc, and longer on a
  scratched one. Untick it to keep the single fast read, at the cost of a wrong
  read passing without a warning.
- **Verify every track with a second read (EAC-style Test & Copy)** — **off by
  default.** Normally Platterpus rips fast and only re-reads tracks that didn't
  match AccurateRip. Turn this on to read *every* track at least twice and keep
  it only once its reads agree — the same guarantee Exact Audio Copy's "Test
  & Copy" gives (independent reads produce the identical audio), for the
  whole disc. When a track is confirmed this way, the EAC-compatible log shows a
  matching **Test CRC** and **Copy CRC** pair for it. It needs *Extra matching
  reads to trust a track* at 1 or more (one matching extra read is the second
  read; at the default 2 each track needs three identical reads), and it's slower
  because it re-reads clean tracks too — so it's off by default; turn it on for a
  maximum-assurance archival rip.
- **Verify with CTDB after a rip** — a second, whole-disc verification against
  the CUETools Database, alongside AccurateRip. **On by default**, and it is a
  network lookup: every rip sends the disc's table of contents to CTDB. Turn it
  off if you would rather not. Its checksum is confirmed on real hardware, so a
  match reads as *verified*; a non-match can only ever under-claim, never falsely
  say "verified". A rip of only some tracks is not checked at all: CTDB checks
  whole discs, so the result says *not run* and how many tracks were ripped,
  rather than anything about the disc.
- **Repair from CTDB after a rip** — when the CTDB check finds a track differs
  from the version most people's copies hold, repair that track from CTDB's
  recovery data, on its own (**on by default**). It only ever replaces a file it
  has proved first: the repaired file must decode to the original plus exactly the
  planned corrections, and the whole disc must then match CTDB's strongest entry.
  The original is kept beside it as `<name>.flac.before-ctdb-repair`, the logs are
  left as the record of the read, and the Details tab says what was repaired — or,
  when it could not be, why, and what you can do (clean the disc and rip again, or
  try another drive). Any copies in other formats are made again from the
  repaired FLAC. Off: a difference is reported and the files are left as ripped.
  With it on, a track whose reads disagree is not read again and again when this
  repair would put it right **and** AccurateRip confirms the result: that is
  checked first, and saves about 20 minutes on a four-minute track. **Archival
  exact** goes on reading for a genuine read first, and repairs only what it could
  not read. That repair is made a minute or two after the rip, so if you start
  another disc before then, Platterpus asks first. If it cannot be made, you are
  told which track it was.
- A track read again and again is also put together from its reads, when no
  one read of it is right all through. A scratch can spoil a different second each
  time, so between them the reads often hold every second right once. Platterpus
  keeps the result only when AccurateRip confirms that exact audio by both of its
  checksums; the log then says how many reads it took and which seconds they gave.
- **Send verified rips to CTDB** — **off, and greyed out in this version.** It
  will send each whole-disc rip that AccurateRip verified on every track, with no
  read errors and nothing repaired from CTDB, to the CUETools database, as EAC's
  CTDB plugin does. CTDB keeps, with each one, your IP address, a random ID made
  once for this install (never taken from your computer) and your drive's name.
  It opens once a test submission has been checked.
- **Verify FLAC files after a rip** — decode each FLAC back and check it against its
  stored checksum (on by default). There is no compression setting: cyanrip
  already writes every FLAC at maximum compression.
- **Write an EAC-compatible log** — on by default, as Exact Audio Copy writes its
  log on every rip (*Archival exact* ticks it): beside cyanrip's own `.log`, a
  second log in the format Exact Audio Copy uses. It records the same rip, and says
  plainly, at the top and bottom, that it is *not* a genuine EAC log (we never
  pretend to be EAC). Its last line is a Platterpus integrity checksum: a SHA-256
  of the whole log above it, at least as strong as EAC's own log checksum but
  openly verifiable — you can confirm the log hasn't been altered with any SHA-256
  tool, no special software needed (`head -n -1` on the file, piped to
  `sha256sum`, reproduces the value).
- **Read offset** — shown here, not changed here: what the next rip does with
  your drive's read offset, for example *+667 samples, applied to every rip*. It
  is a property of the drive rather than of the rip, so it is set in **Settings → Set up drive…** (see *Drive setup* below).
- **Start the rip by itself when a disc MusicBrainz knows goes in** (*When a disc
  goes in*, off by default) — put a disc in while Platterpus is open, and once
  MusicBrainz has matched it a line at the bottom of the window counts down ten
  seconds, with a **Cancel automatic rip** button, then the rip starts as Start rip
  would. It never starts for a disc MusicBrainz does not know, while a rip or a
  test run is going, or for the disc that was already in when Platterpus started;
  a disc with several matches starts once you pick one.
- **Eject the disc after a successful rip** — automatically eject the disc when a rip
  finishes (off by default). You can always eject by hand with the **Eject**
  button next to the drive picker.
- **Show a desktop notification when a rip finishes** — pop a system
  notification the moment a rip completes, so you don't have to watch the
  window (on by default).
- **Picard integration** — off by default. When on, *Launch MusicBrainz Picard when
  the rip finishes* in *Rip as unknown album* starts ticked, so Picard opens after the
  rip to help you add the disc. Platterpus never opens Picard on its own.
  Picard can also find a disc from the rip's **(EAC-compatible).log**: its *Lookup
  CD* from a ripping log file (the wording differs between Picard versions) reads
  the log's table of contents. That works for a rip of the whole disc; a rip of
  some tracks lists only those tracks, which Picard reads as a different disc.
- **Updates offered** (Advanced) — *Stable* by default: **Help → Check for
  updates…** offers finished releases only. *Beta* offers pre-releases too, which
  are published for testing; *Updates* below says what that means.

## Where the app lives

When you accept the "Add app shortcut?" offer, the app
moves itself from Downloads to `~/Applications` and the menu entry
points there — so cleaning out Downloads never removes it.

Declined it, or moved the file since? **Settings → Add app shortcut…** asks the same
question on demand, and is safe to use twice.

## The menus: where each thing lives

Each thing Platterpus does has one place in the menus, in the order KDE puts
them; a second place is only ever a shortcut with the same name.

* **File** — *Check an old rip…*, *Check unsure positions…*, *Quit*.
* **Rip** — *Start rip*, *Rip as unknown album…*, *Find the release by hand…*,
  *Set cover art from file…*; the last two are also on the album's right-click
  menu on the disc panel, as shortcuts to the same items.
* **Tools** — *Check dependencies*, *Diagnose drive access…* and *Run tests…*; *Clean up
  old files…* and *Uninstall Platterpus…* are set apart at the bottom.
* **Settings** — *Configure Platterpus…* (Ctrl+,), *Set up drive…*, *Change
  cyanrip build…*, then *Run setup again…* and *Add app shortcut…* for setup
  itself.
* **Help** — *User Guide* (F1), *Getting started…*, *Check for updates…*, the
  *Report a problem* submenu (*Copy diagnostics*, *Report this drive*, *Open the
  folder of files to send*, *Open logs folder*), and *About Platterpus*.

**Who is over whom.** A question (a yes/no box, *Pick a release*, *Album already
ripped*) holds only the window that asked it, so the others stay usable. The
windows you read or work in (the User Guide, About, Copy diagnostics, Check an
old rip, Check unsure positions, Run tests and the test-script console) never
hold anything, and there is one of each: choosing one again brings the open one
forward. Every window sits over the main window and closes with it, and none
opens unless you, or a test you started, asked for it. Settings holds only the
main window while it is open. While a rip runs, every item that uses the drive,
installs something or changes a setting is greyed out.

**How your install stands.** *Help → About Platterpus* shows it in its *Setup*
section: what the last dependency check found, whether setup has anything left
to do, and whether the selected drive has been set up. Its *Check again* button
runs the dependency check again.

## Updates (Help → Check for updates…)

Asks GitHub whether a newer Platterpus exists and the cyanrip fork whether a
newer ripper build does, and answers both in one reply: what is current, what
has an update, and a button to install each. If Platterpus has one, the app
updates itself: the new version downloads in the background (its window shows
the percentage and the time left, and you can cancel), is verified against the release's published
checksum and its build attestation (one that fails either is not installed), and installs to `~/Applications` — then the app offers to
restart into the new version. Nothing changes if the download fails or
you cancel.

**Update channel** — *Updates offered* on the Advanced tab of **Settings →
Configure Platterpus…** is *Stable* by default. Left so, you are
only ever offered finished releases (`0.6.4`); "you're up to date" then means up to date *on the
stable channel*, and a newer beta may exist that simply isn't offered.

Choose *Beta* and pre-releases (`0.6.4b1`, `0.6.5rc1`) are offered too. Every
beta offer says in the dialog that it is a pre-release, and "Yes" is not
the pre-selected button — so a beta never installs on a keypress you made
without reading. Betas are published for testing: they may contain bugs,
and a beta's rip report can name a ripper build that the cyanrip handshake
has not approved yet (the report says so plainly, and that is expected
during testing, not a fault). You can return to a stable release at any
time by downloading it from the releases page. Leave it on *Stable* unless you
are testing.

## Ripper builds (Settings → Change cyanrip build…)

Separate from the app's own update check, because it is a different
decision. Platterpus rips with an **approved build** of the Platterpus fork of
cyanrip, and which build that is matters: every rip checks the ripper it
actually ran against the build the cyanrip handshake approved, and says so
in the rip report (the log and the EAC-compatible export name the build).

*Change cyanrip build…* lists the builds built into this Platterpus at once,
and asks the fork in the background which builds it has published, listing
the newest under them (or saying why it could not tell). Pick one and press
**Install**. The update check asks the fork too, a few seconds after launch,
and tells you whether a newer build exists. **It installs nothing without
asking.** It says
what the build is and offers **Install it now** when a closed handshake round
approved it, or **Install it anyway** for the build an open round is testing
(the acceptance test needs it) — never the default button, because until a
round approves it every rip you make reports its ripper as *not yet approved*
(the report says `unapproved`): the audio is unaffected and still bit-perfect
if its own checks pass, but the record can no longer say the ripper was jointly
verified. Any other build not yet approved is only described, with the command
to install it deliberately.

**cyanrip update channel** — *Change cyanrip build…* has an **Offer beta
(pre-release) cyanrip builds** tick-box under the published list: off means
stable, the default. A stable build is one the fork offers to everyone, usually
after a closed handshake round approved it, but not always: the offer always
says whether this one is approved. Beta builds are published by the fork for
testing and are expected to change again. Ordering is by the fork's own release counter rather than by version
number, because the fork's version string deliberately tracks upstream's
and cannot be compared.

If you are running a **trial build** (chosen for one round's hardware session,
not a release), the check says so and reports "not determined" instead of
guessing — an unnumbered build cannot be ordered against numbered ones.

## Unsure positions (File → Check unsure positions…)

Lists every place cdparanoia reported a read error or a skip in the last rip, as
the track and the time into it; **Play the selected position** plays five
seconds around it in your audio player. **Choose a file…** opens another rip's
report. An empty list means cdparanoia reported nothing, not that the audio was
verified.

## Checking an old rip (File → Check an old rip…)

Checks a rip already on disk, made by Platterpus or by another ripper, against
AccurateRip and CTDB. **Choose a folder…** picks the folder with its FLAC files
(one per track, numbered, or one whole-disc FLAC with its cue sheet), and
**Check** says per track whether it is *verified* (and at what confidence),
*wrong* (rip that track again), or *not in the database*. If the rip matches
only with its audio moved, it was made with the wrong read offset, and the
check says by how many samples: **Write corrected copies…** writes fixed FLACs,
tags and cover art kept, into a new folder and verifies each one. If CTDB can
repair damaged samples, **Repair into a new folder…** tries it on copies. The
original files are never changed. The findings are saved as a small text file
in the folder of files to send (Help → Report a problem → Open the folder of files to send).

## Cleaning up old files (Tools → Clean up old files…)

Everything Platterpus makes for you to look at or send is in one folder,
`~/Downloads/output-platterpus/`: the files to send (`bundles`), copies of the app's
logs (`logs`), and one folder per test run (`tests`). The app needs none of it, so
you can delete the whole folder at any time, and it comes back when there is
something to put in it. The logs themselves are in `~/.local/state/platterpus/`,
where Linux programs keep theirs. This window lists the old files of both places, by
kind, with their size and when they last changed. Pick how old with **List**, or
*Everything Platterpus does not need* for all of it, untick anything you want to keep,
and press **Move to the Trash**.
You can restore a file from the Trash until you empty it, and emptying it is what
frees the space. The one exception is the group of temporary files a crash left
behind: those are deleted, because nothing in them can be used again.

- A test run that never made its file to send starts **unticked**, because its
  folder is the only copy. A test's own rips are in its folder and go with it.
- Files Platterpus did not make, or whose name could be anyone's, start
  **unticked** too, with the reason beside them.
- What older versions left elsewhere is listed too, such as `~/platterpus-rig`.
- **Never listed:** your music, your settings, the app, and what it still uses: the
  log in use, its record of rip times and drive speeds, and each drive's newest setup
  result. The window does not open while a rip or a test runs.
- **Not offered now**, at the end of the list, is what was left out and why: a test
  that still runs, or a folder that changed in the last hour and may be in use.

## Uninstalling (Tools → Uninstall Platterpus…)

Removes everything the app installed: shortcuts, the
cyanrip/metaflac/flac/cd-paranoia commands, the ripping container, and the app's own settings and logs. Under
**Keep**, tick what to leave in place: *My settings and measured drive data*,
*Logs, test runs and report bundles*, and *MusicBrainz Picard* (only a Picard
Platterpus installed is ever removed; one from your app store stays, with its
settings). **Your music is never removed**, and neither is any folder that holds
it. If Platterpus installed *Distrobox and podman*, a box under **Also remove**
offers to take them out too (left alone, other containers keep working). The list below the boxes shows exactly what will go, and you confirm
before anything is removed. If another Platterpus window is open, you are asked to
close it first.

**Uninstalling to test a clean reinstall?** The project's test plan has the whole
run, three steps and the Full acceptance run, with every check and who makes it:
which boxes to tick, the uninstaller's last line, setup's time, the drive's
offset. *Uninstall and reinstall, then the Full acceptance run*:
https://github.com/rmccann-hub/Platterpus/blob/main/docs/test-plan.md#part-a--uninstall-and-reinstall-then-the-full-acceptance-run

## Drive setup (Settings → Set up drive…)

Sets your drive's **read offset** — the one calibration a bit-perfect rip
depends on (without the right offset, even a clean disc won't match AccurateRip).
For most drives the wizard already knows the right value (from
the bundled AccurateRip drive list) and pre-fills it, so it's a single
**Save offset** click — no disc needed. If your drive has no offset from
anywhere, the window searches for it by itself when an audio CD that AccurateRip
knows is in the drive (cyanrip's offset search), or press **Find offset from
this disc**. Once the drive has an offset, that button reads **Check the offset
with this disc** and checks the saved value against the disc. A searched value
is saved only when two or more of the disc's tracks agree on it, and it never
replaces an offset you typed or one a rip has already confirmed. You can always
type an offset into **Read offset (samples)** by hand. The value is saved for this
drive and applied to every rip it makes (cyanrip's read-offset option). Do
this once per drive.

This window is the one place the offset is changed; Settings only shows it. Below
the number is **Apply this read offset to every rip**, which saving an offset
turns on. Unticking it takes effect at once and means no read offset reaches the
ripper at all, which for most drives is *not* bit-perfect.

The disc panel shows a **Read offset** line for the selected drive telling you
*where* the offset came from and how confident we are — looked up from the
AccurateRip list, entered by hand, or **confirmed by an AccurateRip-matching
rip on your own drive** (the strongest: when a rip matches AccurateRip, the
offset it used is proven correct on your unit, and the line reads "confirmed —
two independent sources agree"). If two identical drives are connected, or the
recorded offset disagrees with the offset that will be applied, a warning
appears there so a wrong offset can't pass unnoticed.

The wizard also measures your drive's **audio cache**, by itself, once per
drive: the first time it opens with an audio CD in the drive (or as soon as you
insert one while it is open), it checks whether your drive returns *cached* audio
on a re-read. It takes a few minutes; **Skip check** stops it, and
**Re-analyze cache** runs it again later. Defeating that cache is
what makes a re-read actually reach the disc — the guarantee behind bit-perfect
verification. The measured Yes/No is saved per drive, shown in the disc panel's
**Cache defeat** line, and recorded in the EAC-compatible log. If the drive can't
give a clear answer it stays "not measured" — Platterpus never claims a result it
didn't measure. (This uses `cd-paranoia`, installed for you by *Set up Platterpus*;
without it, ripping is unaffected — only this verdict stays unmeasured.)

It then checks, also by itself and once per drive, whether the drive **reads
slower when it is asked to**. Slower re-reads help with a scratched disc, but some
drives take the request and read on as fast as before. The check reads about
twenty seconds of the CD at the drive's own speed and again at 4×, and compares;
it takes about two minutes, writes nothing to your music folder, and works with
any full-length audio CD. **Skip check** stops it and **Check speed** runs it
again. The answer is saved for the drive and shown in the disc panel's **Slower
when asked** line. A rip then goes by it: a drive that does not slow down is not
asked to, which saves a whole read of a damaged disc, and one that does is asked
down to 2× even for a disc it already reads slowly. When the check cannot be sure
it says so and why, and each rip finds out for itself.

**After a change, the drive is checked again.** Each drive's saved
measurements remember what they were taken with: the Platterpus version, the
cyanrip build, the ripping container, the drive's firmware and the Linux
kernel. When any of those changes (a new install, a reinstall, an update, a
different cyanrip build, a container rebuilt by setup, a firmware or kernel
update), the main window says so once at the bottom, and the *Drive* line in
*Help → About Platterpus* says the same. The next time an audio CD is in and nothing else is reading
the drive, **Set up drive** opens by itself and checks everything again: what
the drive declares, the audio cache, whether it reads slower when asked, and the
read offset against the CD. Your
saved offset is kept: if the CD shows a different one, both are shown side by
side and you decide whether to save the other. **Later** (or closing the
window) puts it off until Platterpus next starts. When it finishes, a short
**drive review** says what was checked, what changed and what stayed the same;
it is saved with the drive and written to the log. A rip started before then is
not held back; its report notes that the drive's measurements were taken with an
older setup.

## Troubleshooting

- **Disc not detected, or the first scan failed** → click **Rescan disc**
  (next to Refresh). The first read sometimes happens while the disc is
  still spinning up; a rescan almost always works.
- **No drive found** → *Tools → Diagnose drive access…*; if it's a permissions
  problem it will tell you the exact `usermod` command to run (then log out and
  back in).
- **The Drive line says "⚠ … is not answering"** → your computer lost contact
  with the drive: it was unplugged, its power dropped, or its cable is loose.
  Check the power and the data cable. You do not have to restart Platterpus or
  press Refresh: it looks for the drive every few seconds, uses it again when it
  comes back (even if Linux gives it another name, such as `/dev/sr1`), and reads
  the disc again. If it is the same disc, the release you chose and your edits are
  kept. The warning appears after ten seconds, so a drive that drops out for a
  moment and returns says nothing, and a drive that is only busy never shows it.
- **Drive keeps spinning after Cancel (or during a stuck scan)** → click
  **Force stop**.
- **One track reads for hours and you want the rest of the disc** → click
  **Stop this track**; the rip goes on with the next track.
- **Window goes black during a rip (KDE Plasma 6 / Wayland)** → the app now runs
  through XWayland automatically to avoid this. If you ever want native Wayland
  instead, launch with `QT_QPA_PLATFORM=wayland`.
- **A Platterpus window takes the keyboard while you work in another program** →
  it should not: a window it opens then stays under yours. Versions up to 0.7.141
  did it after **an update restarted them**, because the restarted copy ran as a
  native Wayland program, where the desktop gives every new window the keyboard.
  Close Platterpus and start it from the menu. If it still happens, **Help →
  Report a problem → Copy diagnostics** says whether XWayland could not be used.
  With `QT_QPA_PLATFORM=wayland` set, it is expected.
- **Disc not identified** → check your network; you can still rip via *Rip → Rip as
  unknown album…* and tag later.
- **Platterpus disappeared, or froze and you had to close it** → start it again, then
  **Help → Report a problem → Copy diagnostics**. How the last run ended is in it,
  with what Platterpus was doing when it crashed or stopped answering.
- **Something else** → **Help → Report a problem → Copy diagnostics** is the fastest answer. It
  shows the Platterpus and cyanrip versions, your environment, and every problem
  the app noticed this session — with the exact command that failed, its exit
  code and everything it printed — in one block you can copy straight into an
  issue or a message. Nothing to find on disk.
- **If you would rather attach a file** → **Help → Report a problem → Open the
  folder of files to send** opens `~/Downloads/output-platterpus/bundles/`, the one folder where every file
  Platterpus makes for you to send goes: each rip's **report bundle** and each
  test run's **test bundle**, every one named for what it is and when
  (`platterpusReportbundle…`, `platterpusDisccensus…`). Each already carries
  the app log, so one file is all you attach. **Help → Report a problem → Open logs folder** opens
  a folder with a fresh copy of `log.txt`, and of `problems.txt`: only the warnings,
  errors and crashes, which is the quicker one to read. The app keeps its own in
  `~/.local/state/platterpus/`, where Linux programs keep their logs, so emptying
  your Downloads folder loses nothing. For a *verbose* log, turn on
  **Debug logging** in Settings, reproduce the problem, then send the next
  bundle — the log records every step (off by default to keep the log light).
- **If a rip failed** → the album folder also holds a `.platterpus.json`. A rip that
  failed or was cancelled before cyanrip wrote its log has no album folder: its report,
  `platterpus-rip-failure.platterpus.json`, is in your **Output directory**, with the
  ripper's own output and this session's debug log, and that rip's report bundle carries it.

## Reporting a problem

Three steps, in this order:

1. **Copy** — choose **Help → Report a problem → Copy diagnostics** and press **Copy to
   clipboard**. The block names your versions and every problem the app
   noticed this session, with the exact command that failed and what it printed.
   Your home folder shows as `~` and this computer's name as `host`, and the
   block ends by saying how many it replaced, so it is fit to paste in public.
2. **Attach, if it was a rip** — press **Report bundle** under the finished
   rip's results. It packs the rip's log, its report and the app's log into one
   file in the folder of files to send (**Help → Report a problem → Open the
   folder of files to send**). A test run packs its own test bundle there by itself.
   Home folders are replaced in it too, except in the signed logs, which must stay
   exactly as written; the line about the bundle says how many keep yours.
3. **Send** — open a new issue at
   https://github.com/rmccann-hub/Platterpus/issues/new, paste what you copied,
   and attach the bundle. If GitHub says the file is too large to attach, put it
   on any file-sharing service and paste its link in the issue instead. Nothing
   is sent for you.

## Running the full acceptance test

**Tools → Run tests…** is the whole thing in one click. If a newer Platterpus is
out, the screen says so before you start (it asks GitHub when it opens). Choose a test
and press **Run**: Platterpus makes a session folder, holds off sleep, idle and
lid-suspend for the duration, runs the test, drops the sleep lock again, and
packs everything into **one** `.tar.gz`, the **test bundle**. It goes to the one
folder of files to send, `~/Downloads/output-platterpus/bundles/`, named for the test and
the time (`platterpusDisccensus20261205t161014z.tar.gz`): every test, and every
rip's report bundle, puts its file in that same folder. The run's working files
stay in its own session folder in `~/Downloads/output-platterpus/tests/`: the test
rips (not your music library, and your folder settings come back afterwards),
the transcript and the screenshots. When it finishes it names the file and
offers to open the folder of files to send, and **Help → Report a problem →
Open the folder of files to send** opens it at any time. There is nothing to download and nothing
to run afterwards; send that one file. **Where to send it:** open a new issue at
https://github.com/rmccann-hub/Platterpus/issues/new, say what you ran, and
attach the file. If GitHub says the file is too large to attach, put it on any
file-sharing service and paste its link in the issue instead. The box at the end
of the run says the same. If steps failed, it names their sections in two
groups: the ones a release must pass, and the ones that are only recorded.

**If a test is cut short** by a closed window, a crash or a power cut, start
Platterpus again: it packs what the test had, with the logs and every step up to
that moment, and a line at the bottom of the window says when the file is there.

**Three ways to choose**, one tab each:

- **Pre-built and yours** lists the pre-built tests, then every script in your
  own scripts folder (`~/.config/platterpus/scripts/`), each marked *(yours)*.
  **Full acceptance** is everything, in one run, and **your turns come
  first**: start it with a CD MusicBrainz knows, with at least 5 tracks, in the
  drive (one AccurateRip knows too lets every accuracy check give a verdict),
  and stay for its first hour or two. About two minutes in, the tray opens and
  the test window says **what the run still wants**: a disc MusicBrainz does not
  know, a CD-R you burned, a scratched or damaged disc, and two discs from the
  same set, one after the other. Put in **any disc you have, one at a time, in
  any order**: the run reads each one once and runs every part it is good for
  while it is in, and one disc can be several of these (a CD-R of your own
  recordings is both a CD-R and a disc MusicBrainz does not know). If a disc is
  scratched or damaged, click **This disc is damaged** in the test window before
  you close the tray on it. Any other disc is counted too. Each wait is up to
  twelve hours, and the run carries on by itself once the drive has read the
  disc. When you have no more discs, close the tray with no disc in it (or put
  back a disc this run has already read): whatever is still wanted is declined,
  not failed, so a run with only one disc is not made harder. The run then asks
  for the disc you started with, back (if it is in already, nothing happens),
  your last disc change, and a few minutes later may ask you twice to press the
  drive's eject button once: while cyanrip searches for the drive's offset, and
  while a rip holds the tray locked. Then you can go:
  it rips that disc twice (once fast, once reading every track at least twice)
  plus shorter partial rips and five repeat rips, runs every other test that
  reads it (Disc ISRC, the over-read probe and Read-speed cap; Drive mode and
  Drive speed only on the test rig's own disc), about eleven hours on the test
  rig, and **ends by itself**. Its transcript says which disc filled which need
  and which were declined. The list gives each test's length, worked out from
  its script at your drive's own speed, learned from its last five rips.
  Before your drive has made a rip here, the list uses the project test rig's
  speed, says so, and gives a wider range: at the project test rig's recorded
  speed the Full acceptance run is about 5 to 17 hours with every kind of disc
  it asks for (5 to 18 while a newer cyanrip build is being tested, when it also
  compares that build with the approved one; less with fewer discs; the rig's
  last four runs on one disc alone took 11½ to 12½ hours),
  plus the time you take to change discs and a damaged disc's reads: the
  first run given every kind of disc, on 2026-12-25, took 18 h 40 min. **Full
  acceptance, one disc** is the part on the disc you start with, alone, with
  no disc to change, so it can run with nobody there until its last step,
  closing the test window while a rip reads; it is not evidence, only the
  whole run is.
  **Standard acceptance**, half an hour to two hours, answers
  "is a normal rip right?". **Quick acceptance**, under ten minutes, answers
  "does it still work?". Both are the Full script at a smaller size, on the
  disc you start with only: they never ask for another disc. **Four bundles** put
  related tests in one run: **Drive tests** (Drive mode, Drive speed and
  Read-speed cap, its last step yours), **All discs census**
  (the Disc census of every disc you have, asking for each in turn), **Damaged
  disc** (with the damaged disc in: Read-speed cap's damaged-disc test, then a
  secure re-read of tracks 1 to 17) and **Short checks** (Quick
  check, Drive setup check, Disc ISRC and the over-read probe). Every single test is still there on its own: the **Quick check**
  rips one track before a Full acceptance run; **Repeat
  rips ×5** rips the whole disc five times and checks every track verified in
  every run with the same CRC each time; the **Drive setup check** reads the
  drive's offset, cache and speed once; the **New release, short test** is for
  the first minutes after an update: it asks for one press of the drive's eject
  button, stops a rip by force, checks that the finished tracks still hold their
  music, and rips once more. It opens and closes the tray by itself. The other tests, the **Over-read probe** among
  them, are the ones we may ask you to run.
- **Combination** runs the built-in tests you tick, in a fixed order, and adds
  the setup they need (the ripper, the drive's offset, an identified disc) once.
  Disc ISRC is there too; the drive tests run together in the Drive tests
  bundle, and the over-read probe in Short checks.
- **Script file** runs any file you choose, after checking it: plain text, not
  too large, and every line a step the script language knows.

The box under the choice says what will run, roughly how long it takes, and
whether it counts as evidence. **Edit script…** opens the chosen test in the
test-script console instead, to read or change it first.

**What each test is for, and when to run it**, one line each, in the words
Run tests uses:

{tests}

**A disc MusicBrainz does not know has a test of its own, and a part of Full.**
The Full acceptance run stops when it cannot identify the disc it starts with,
because every rip after that would be about a release nobody chose; its
unknown-disc part runs on whichever disc you put in that MusicBrainz does not
know.
**Unknown-disc acceptance** runs the same path on its own: put in a disc
MusicBrainz does not know, with at least two tracks (a CD-R of your own
recordings is the reliable choice), and it accepts *Rip as unknown album*, rips
two tracks, and checks the placeholder tags and the report. About 15 minutes,
the same session folder and the same one file to send. On a disc MusicBrainz
knows, it stops in its first minutes and says so.

**By hand, during and after a Full acceptance run.** The run says each of
these in its test window when it gets there. Two small windows tell you which
kind of moment it is, without taking the keyboard: **⚙ Drive test in progress:
don't touch the tray** while a step opens and closes the tray by itself, and
**✋ Your turn**, naming the disc to put in (or the button to press) with the
time left, with one desktop notification; each closes by itself when its step
is done.

**If the drive goes away during a test** (its cable came loose, or it lost
power), the test waits instead of failing every step that is left, and the
**✋ Your turn** window asks you to check the drive's power and cable. When the
drive is back, the test reads its disc again and carries on by itself. If it is
not back in ten minutes, the test stops, says which drive went, and still packs
its bundle. A drive that is only slow or busy never stops a test. Steps that
failed before the drive came back stay failed: a test that needs a whole,
passing run has to be started again.

- **Thirty quiet minutes** (section R1): the drive sits idle so it spins down by
  itself. Nothing is wrong; leave the drive alone.
- **A quiet hour** (section R4): after the five rips in a row and a cache probe
  while the drive is hot, the drive sits for an hour with nothing reading, so it
  cools, then reads tracks 3 and 5 again. It adds about 70 minutes to the run.
  Nothing is wrong; leave the drive alone.
- **Your other discs** (sections Z7 and Z8): one at a time, in any order, as
  above; close the tray with nothing in it when you have no more. Then the run
  asks for the disc you started with, back (section Z17): your last disc change.
- **Two presses of the drive's own eject button**, a few minutes after the disc
  you started with goes back. **First** (section X8), a window asks you to come to
  the drive: click *I am at the drive* when you are there. A search for the drive's
  offset then starts; when the window says to press, press once. The tray should
  open. There is nothing to click. This one is asked only where the installed
  cyanrip is the fork's `.42` or later. **Then** (section X7), while a rip reads:
  press once and click *I pressed the eject button*. This time the tray should stay
  shut; it is asked only while the tray lock holds, as it did on the test rig on
  2026-12-14. **Whenever the tray opens, leave the same disc in it and leave it
  open**: the test looks for that, closes it itself and reads that disc again. Then
  nothing else needs you until the run ends by itself.
- **After the run**, with that disc still in: run **Close the
  console mid-rip** (about two minutes: close its test window with its close
  button while the rip reads; until 2026-12-16 this was the Full acceptance
  run's last step). Then suspend the computer and wake it, then run **Disc census**;
  restart it, then run **Disc census**; power it off fully, then run **Disc
  census**. Send each bundle.

**What the Full acceptance run cannot do**, so you do it by hand or it waits:
closing the test window while a rip reads (closing it ends a run, so it is its
own test, above); the restart, power-off and suspend above (a run ends with
its computer); the
Walkthrough pictures (a fresh account, so no real name shows); the eject button
under a held tray lock (above); discs you may not have (pre-emphasis, a hidden
track before track 1, CD-TEXT, a data track: the run's disc loop finds them if
you do);
a drive AccurateRip does not list; a second computer and distro; **Tools →
Uninstall Platterpus…**, a real update to a newer release, and a first-run setup without the
container. The project's test plan says why for each.

**Only the whole Full acceptance run counts as evidence** toward a version or a
handshake close. Any other test says so at the top of its transcript, and a
smaller size marks every section it left out.
Every size starts from the same baseline: each setting is set to its shipped
default, or kept on purpose, and your own settings come back when the run ends.
The read offset is your drive's own, not one typed into the script.

**Before you start, check the ripper.** **Settings → Change cyanrip build…**
opens with the build the run needs already selected: press
**Install**. The run's first section checks that the ripper is the build the handshake
record expects, and fails in the first few seconds, before any drive time is
spent, if it is not. Newest is not always the one it expects.

If the sleep lock cannot be taken — no session bus, or no permission for it —
the run still goes ahead and says so rather than stopping. A run that happens and
might get suspended beats a run that did not happen.

The archive carries everything, so it is the only file you send: the
transcript and the run's report, this app's log, the drive-speed history and its chart, your
settings, the version of every component, the drive report, the screenshots
the run took, cyanrip's own record of every read it made, and every rip
folder's text artifacts: rip logs, cue sheets, reports, checksums. **No audio, ever** — the filter is a list of what may
go in, not a list of what may not, and anything excluded is named in the
archive's `MANIFEST.txt` rather than dropped quietly. That file also gives every
included file's SHA-256, so whoever receives the archive can check each file
against the hash this app wrote. Your home folder's path is written as `~` in
the text files, except in signed rip logs, which stay exactly as written.

## Running your own tests without being there

Platterpus can drive its own interface. **Tools → Run tests… → Edit
script…** opens a console where you type a batch of steps — open a dialog, check what is
on screen, take a screenshot, run the ripper and assert its exit code — and each
step runs against the real window, one at a time, the way a person would. Press
**Commands** in that console for the full list of steps. To open a script in it,
choose the test on **Tools → Run tests…** and press **Edit script…** there.
The console's **Run** starts a test session just as Run tests does: the run
keeps everything in its own session folder, and your settings are put back
when it ends.

Two settings, both on the Run tests screen under *Run this at start-up* and both
saved the moment you change them, make it usable when you are not at the
machine:

- **Start-up script** — the batch the console loads when it opens. Choose a test
  and press **Use this test**; a test made of built-in blocks is written to your
  scripts folder first. A file you keep in your own editor is re-read every time
  it runs, so editing it needs no restart.
- **Run it automatically when Platterpus starts** — with this on *and* a
  start-up script set, launching Platterpus **is** the test run. Both have to be
  set on purpose; neither does anything alone.

A failing step does **not** stop the batch. Every step records pass, fail or
error and the run continues, so you come back to a complete transcript rather
than to one line about the first surprise. Save it with **Save transcript…**, or
copy it out of the window.

There is also **`--run-script FILE`** to run one batch for a single launch
without changing your settings, and **`--rig-session FOLDER`**, which runs the
whole unattended hardware-session harness — both versions, `--doctor`, the
ripper's own `--diagnostics` record (a rip never sends it; not its `--cache-probe`, which rips the whole disc), pre-gap screening,
a library audit and the handshake status — writing one artifact per step into
FOLDER. Neither needs a source checkout; they work from the AppImage.

The script vocabulary is a fixed list of named actions, and nothing in it can
run arbitrary code.

## Checking your rips afterwards

Every rip writes a `.platterpus.json` beside the audio, and since v0.6.1 that
file contains a **`self_check`** block: the app audits its own work at the
moment it finishes and records what it found. You do not have to run anything —
it is already there.

To check a whole library at once, from a terminal:

    {cmd} --audit-rips ~/Music/rips/

It is **read-only** — it opens files and prints; it never moves, deletes or
re-rips anything. Per album it answers:

- **Which cyanrip built this rip** — the Platterpus fork, unmodified upstream,
  or *not determined*. It matters because the fork records pre-gap, sample-peak
  and per-track timing detail that upstream cannot, so two logs of the same disc
  from the two binaries are not interchangeable evidence.
- **Whether the ripper said it finished**, in its own words and with its own
  track count — not our guess from how many tracks its log happened to mention.
- **Which disc of a multi-disc set** the tags came from. If it says *could not
  determine*, check the track titles against the sleeve before keeping the rip:
  they may belong to a different disc of the set.
- **Whether the audio files the log claims actually have bytes in them** (see
  *Stopping a rip*).

## Which ripper made this? (the log's `Ripper build:` line)

Near the top of every EAC-compatible log there is a `Ripper build:` row naming
the exact cyanrip binary. It is always present — when the build cannot be
identified it says so, rather than staying silent, because an absent row would
read as "nothing unusual" in a log that carries a checksum.

**Tools → Check dependencies** reports the same thing
*before* you rip. It names the build next to the version — which matters
because the version alone cannot tell you: the fork keeps upstream's version and
adds only build metadata, so `cyanrip 0.9.3` and
`cyanrip 0.9.4-rc2+platterpus.18 (platterpus-fork-…)` look equally normal.
If the check says **"unmodified upstream, NOT the Platterpus fork"** it also says
how to fix it. (`--doctor` reports the same from a terminal.)

## Getting the Platterpus fork of cyanrip

Platterpus runs a *forked* cyanrip. Everything the archival log says beyond
upstream's output — per-track pre-gap length and where it came from, sample peak,
per-track extraction speed and elapsed time, the ripper's own "rip completed"
footer, and the command line it received — comes from that fork. Upstream cyanrip
still rips perfectly and bit-perfectly; its logs simply cannot carry those rows,
so they do not reach EAC parity.

**Settings → Run setup again…** installs it for you, no terminal needed. The
wizard installs upstream's packaged build first (fast, signed, and it brings in
every library the fork needs), then builds the fork from the exact commit this
release was tested against, installs it, points `~/.local/bin/cyanrip` at it, and
**checks that the installed binary reports the expected fork build tag** before
calling the step done. If the build fails — no network, a missing header — you
are left with the working upstream ripper rather than none, and the dependency
check will say so.

Re-running the wizard is safe and is how you move to a newer pinned fork: the
step re-checks which build is actually on the ripping path, so a fork build from
an older commit is rebuilt rather than accepted.

## More

- Project & issues: see **Help → About Platterpus** for links.
- Dependencies (cyanrip, MusicBrainz Picard, etc.) are checked automatically at
  launch and from Tools → Check dependencies. A Picard your app store installed
  counts: Platterpus looks in your own Flatpak installation and the system's, and
  offers to install Picard only when neither has it. If an install fails, the
  window shows the installer's whole message under its row, ready to copy.

## How it's wired

For the curious; you never need this to rip. Platterpus runs on your desktop
and calls the ripping tool at `~/.local/bin/cyanrip`, which does the actual
ripping inside a small Linux container called `ripping` (made with
Distrobox). You don't interact with the container directly — Platterpus
handles it.
"""


def user_guide() -> str:
    """The user guide with every command example naming *this* install.

    **Why the guide is a template rather than finished text.** It used to print
    ``platterpus --compare …`` and ``./platterpus-x86_64.AppImage --audit-rips …``
    literally. Each of those is correct for exactly one distribution channel and
    produces ``command not found`` on the other: there is no ``platterpus`` on
    ``PATH`` for an AppImage user, and an AppImage user's file is rarely at the
    path the second example hardcodes. Since the AppImage is this project's
    *primary* channel, the guide's own worked examples were broken for most of
    the people reading them — the cyanrip fork reported the same string in the
    update dialog as the only thing that had actually blocked the operator, twice
    (round 8 lap 7 §H).

    :func:`build_info.self_invocation` resolves the token that works here, so the
    reader can copy the line out of the dialog and have it run. Imported inside
    the function to keep this module import-light and free of import cycles — it
    is also imported by tooling that has no reason to load ``build_info``.
    """
    from platterpus.build_info import self_invocation

    return USER_GUIDE.replace(INVOCATION_TOKEN, self_invocation()).replace(
        TESTS_TOKEN, prebuilt_test_lines()
    )


def prebuilt_test_lines() -> str:
    """One Markdown line per pre-built test: its title, what it is for, and when.

    Read from :data:`platterpus.uiscript.prebuilt.PREBUILT`, the list Run tests
    shows, at render time, so a test added there is in the Guide the same day
    (TASKS R290, gap G17). Imported inside the function for the reason
    :func:`user_guide` gives: this module stays import-light. A test with no
    *when* line still gets its title and purpose, never a blank.
    """
    from platterpus.uiscript.prebuilt import PREBUILT

    return "\n".join(
        f"- **{test.title}**: {test.about}"
        + (f" *When:* {test.when}" if test.when else "")
        for test in PREBUILT
    )
