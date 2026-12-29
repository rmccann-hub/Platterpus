# Getting started

This guide takes you through your first archival rip: one ordinary audio CD, from
downloading Platterpus to a folder of verified FLAC files. Allow about twenty minutes
for the setup, plus the rip itself, which depends on the disc and the drive.

You need an audio CD, a CD, DVD or Blu-ray drive, and an Internet connection, because
the disc is looked up on MusicBrainz and checked against AccurateRip and CTDB.

Words in bold, like **Start rip**, are labels you will see in the app, spelled as
they appear there.

![Four steps in a row. 1, download the AppImage and open it. 2, answer Yes when Platterpus offers to install the ripping tools: cyanrip goes into its own container, in up to 20 minutes. 3, Set up drive opens by itself: press Save offset, once per drive. 4, insert the disc, check the album, press Start rip and read the verdict. After an update, a reinstall or a firmware change, the drive is checked again by itself the next time an audio CD is in.](diagrams/setup-steps.svg)

## 1. Download Platterpus and open it

Download `platterpus-x86_64.AppImage` from the project's Releases page on GitHub. It
is one file: there is nothing to install.

Before it can run, your system has to be told that the file is a program. In your
file manager, right-click the file, open its properties, and on the permissions page
tick the option that lets it run as a program: in KDE's Dolphin it is *Is executable*,
in GNOME's Files *Allow executing file as program*. Then double-click it.

## 2. Let Platterpus set itself up

The first time it opens, Platterpus may offer to add itself to your applications
menu. Accept if you want it there.

It then asks **Install the ripping tools and set up your drive?**, one question for
both. The ripping tool, cyanrip, runs in a small container, apart from the
rest of your system, and Platterpus installs it for you. Answer **Yes**. The first
time it takes up to twenty minutes. If your system has no Distrobox or container
runtime yet, setup installs those two on it, and asks for your password once. When it
is done, **Set up drive** opens by itself (section 3), with no second question. Nothing
here needs a terminal.

![How Platterpus reaches its ripping tool. Platterpus, the window you use, hands the rip to cyanrip, which runs in a small container called ripping so it never touches the rest of your system, and reads your CD drive. Platterpus looks the disc up on MusicBrainz, the Cover Art Archive and CTDB itself, and the rip goes into your music folder, one folder per album.](diagrams/how-it-reaches-cyanrip.svg)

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

## 3. Set up your drive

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

## 4. Look at the settings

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

## 5. Insert the disc

This is the main window, part by part. The guide's steps from here on happen in it.

![A numbered map of the main window, top to bottom. 1, the menus: File, Rip, Tools, Settings and Help. 2, the drive list, with Refresh, Rescan disc and Eject. 3, the disc: the MusicBrainz match, the read offset, the cover art and Disc details. 4, the album: Album artist, Album title and Year. 5, the track list. 6, Start rip and Cancel. 7, the progress bar and the status line, where the verdict appears when a rip ends. 8, the Details and Live log tabs. 9, the rip's files: View log, View report, View cue, Open rip folder and Report bundle.](diagrams/main-window.svg)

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

## 6. Rip

Press **Start rip**. Every track is ripped unless you untick it in the track list.

The progress bar shows how far the rip has got, with the track being read and an
estimate of the time left. You can press **Cancel** at any time.

## 7. Read the verdict

When the rip finishes, a verification banner appears above the results and stays
there. Its words say the result; the colour only repeats them:

| Banner | What it means | What to do |
|---|---|---|
| Green, *Bit-perfect* | Every track matches other people's rips of the same disc in AccurateRip. This is the archival standard. | Nothing: keep the files, the logs and the report together. |
| Amber | Some tracks matched and some did not. The table below the banner says which. | Read section 9. |
| Grey | AccurateRip has no rips of this disc to compare with. That is not a failure, but the audio has not been checked against anyone else's. | Look at the CTDB result, the other check. |

The per-track results are in the table below the banner, and the CTDB result is on
the **Details** tab.

## 8. What you get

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

## 9. If a track is not fully verified

Two results deserve a second look:

- *One frame only*: AccurateRip matched one frame of the track, 1/75 of a second,
  and nothing else. The rest of the track is not verified.
- A track that needed heavy re-reading, or whose reads never agreed: the drive could
  not read it the same way twice.

Clean the disc and rip it again. **Help → User Guide** explains every result in
full, and how to compare the new rip with the last one.

*Last updated for Platterpus v0.7.144.*
