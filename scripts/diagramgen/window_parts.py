"""What the guide's map of the main window shows: its parts, in order (TASKS R314).

**A drawn map, not a screenshot, and why.** The offscreen platform can grab the
real window, and that was tried. It was not the honest choice here, for three
reasons:

* KDD-42 W2 reserves the guide's photographs for the rig: Breeze light, one
  window size, a real disc. A grab made here is Fusion, with whatever fonts the
  machine running the script has, around an empty or a made-up album. Shown in
  the guide it would look like evidence of the window a user sees, and it is not.
* A grab cannot be checked for being current: its pixels change with the fonts
  installed where it is made, so a ``--check`` could only compare something
  weaker than the picture.
* What a map claims can be checked, all of it: which parts the window has, what
  each is labelled, and their order from top to bottom. ``tests/test_diagrams.py``
  builds the real window offscreen and holds every label drawn here to a widget
  that shows it, and the parts to the window's own order.

So the map draws the window idle, as it opens with no disc, and says it is a map.
:data:`PARTS` is the model both the drawing (``window_map``) and the test read,
and :func:`say` is the one way the drawing may write a word of the app's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class Part:
    """One numbered part of the window: its name, what it is for, and the app's own
    words drawn in it. The first label is the part's anchor, the widget whose
    place in the real window the order test reads."""

    name: str
    says: str
    labels: tuple[str, ...]


#: The parts, top to bottom.
PARTS: Final[tuple[Part, ...]] = (
    Part(
        "The menus",
        "Rip has Find the release by hand and Rip as unknown album; Settings has "
        "the settings and Set up drive; Help has this guide.",
        ("File", "Rip", "Tools", "Settings", "Help"),
    ),
    Part(
        "The drive",
        "Choose the drive the disc is in. Rescan disc reads it again.",
        ("Refresh", "Rescan disc", "Eject", "Drive:"),
    ),
    Part(
        "The disc",
        "What Platterpus found: the MusicBrainz match, the read offset and the "
        "cover. Disc details has the disc IDs and the AccurateRip result.",
        (
            "MusicBrainz match:",
            "Read offset:",
            "Cover art:",
            "Disc details",
            "Drive:",
            "No cover",
            "Set cover art from file…",
        ),
    ),
    Part(
        "The album",
        "The tags written into every file. Correct anything that is wrong here.",
        ("Album artist:", "Album title:", "Year:"),
    ),
    Part(
        "The track list",
        "Untick a track to leave it out. After the rip, each track's result is here.",
        ("Rip?", "#", "Title", "Artist", "Length", "Status"),
    ),
    Part("Start rip", "Starts the rip. Cancel stops it.", ("Start rip", "Cancel")),
    Part(
        "Progress, then the verdict",
        "How far the rip has got and the time left. When it ends, the verdict "
        "appears here and stays.",
        ("0% of the rip", "Idle."),
    ),
    Part(
        "Details and the live log",
        "The CTDB check and the album loudness; the ripper's own output.",
        ("Details", "Live log"),
    ),
    Part(
        "The rip's files",
        "Its log, its report and its cue sheet, its folder, and the bundle to send.",
        ("View log", "View report", "View cue", "Open rip folder", "Report bundle"),
    ),
)


def say(part: int, words: str) -> str:
    """``words``, refused unless they are one of part ``part``'s labels.

    Every word of the app's that the map draws goes through here, so every one
    is in :data:`PARTS` and so in the test that holds it to the real window.
    """
    if words not in PARTS[part].labels:
        raise ValueError(f"{words!r} is drawn but not among part {part + 1}'s labels")
    return words
