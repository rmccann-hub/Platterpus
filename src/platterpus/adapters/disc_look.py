# SPDX-License-Identifier: GPL-3.0-only
"""The words for a look at the disc: ``cyanrip -I``, asked for one track only.

**Why one track (TASKS R532, issue #738).** ``-I`` prints the disc's IDs, its track
count, its catalogue number and its own text in a header, then a block for each track.
For each block it searches that track's sub-code for an ISRC (200 sectors when the drive
gives none, ``cyanrip@178ed48:src/cyanrip_main.c:2117-2135``), and we read none of it:
a rip reads every track's ISRC again. On a slow drive that was 15 to 25 seconds a
track. ``-l 1`` leaves the header as it is, apart from its ``Tracks to rip:`` line,
and prints one block.

**When every track is asked for.** Two cases:

* the disc's own text gives titles for more tracks than one block shows, and
  MusicBrainz has no release for it, so the titles are needed (TASKS R206);
* the disc's first track is not number 1. Rare, and allowed. cyanrip then refuses
  ``-l 1`` (:func:`first_track_is_not_one`) and the look is made again in full.
"""

from __future__ import annotations

import re
from typing import Final

from platterpus.parsers.cyanrip_cd_text import CD_TEXT_PRESENT, CdText

#: "This track only". Track 1, because the first track's number is not known yet.
ONE_TRACK: Final[tuple[str, str]] = ("-l", "1")

#: cyanrip's refusal of a track the disc does not have (``src/cyanrip_main.c``).
_NO_SUCH_TRACK: Final[re.Pattern[str]] = re.compile(
    r"Invalid rip index 1, list has \d{1,3} tracks?!"
)


def look_args(device: str, *, every_track: bool = False) -> list[str]:
    """The disc scan's argv after the binary. ``-N``: no lookup of its own (rule 5)."""
    args = ["-I", "-N"]
    if not every_track:
        args += ONE_TRACK
    return [*args, "-d", device] if device else args


def text_was_left_out(cd_text: CdText) -> bool:
    """Whether the disc's header counts more tracks with text than were printed."""
    claimed = cd_text.claimed_tracks_tagged or 0
    return cd_text.state == CD_TEXT_PRESENT and claimed > len(cd_text.tracks)


def first_track_is_not_one(said: str) -> bool:
    """Whether ``said`` is cyanrip refusing ``-l 1`` because there is no track 1."""
    return _NO_SUCH_TRACK.search(said) is not None
