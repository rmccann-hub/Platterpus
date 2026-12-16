# SPDX-License-Identifier: GPL-3.0-only
"""The whole disc's rows for a partial rip's *TOC of the extracted CD* (TASKS R369).

**Why this exists.** EAC prints the whole disc's table of contents in that table,
whatever was extracted. Our EAC-layout log printed only the tracks of the rip,
with a *partial* note in the heading. MusicBrainz Picard reads a disc ID from
that table (*Lookup CD* from a ripping log), and it finds the table by its
column layout, so it never sees the note: given a rip of tracks 1 and 2 of a
14-track disc, it computed the ID of a two-track disc and said nothing. Of the
244 EAC-layout logs filed on `evidence` by round 45, 119 partial rips gave
Picard a wrong disc ID that way, and 49 more were refused (`TASKS.md` R369).

**Where the whole table comes from.** The disc scan (``cyanrip -I``) prints
MusicBrainz's submission address, whose ``toc`` is the disc's table of contents
(``submit_url_toc.py`` reads it). Its offsets are each audio track's start plus
the 150-sector lead-in; EAC's *Start sector* is the same start without them, and
each track ends one sector before the next one starts (the last, one before the
lead-out). So every row is derived from the disc's own TOC, not guessed.

**Which disc.** The scan is of the disc in the drive NOW; the rip was of the disc
in the drive THEN. A table from another disc would be worse than none, so the
TOC is used only when the MusicBrainz disc ID computed from it is the one the
ripper's own log printed (``DiscID:``). When they differ, or either is missing,
there are no rows, and the caller says so instead of printing the selected
tracks alone (which a reader of the table would take for a shorter disc).
"""

from __future__ import annotations

import base64
import hashlib
from typing import Final

from platterpus.submit_url_toc import DiscToc

#: The lead-in every MusicBrainz offset carries: 2 seconds of 75 sectors.
LEAD_IN_SECTORS: Final[int] = 150

#: One row of the table: the track number, and its start and end sectors (both
#: ``None`` for a track the TOC does not list, which is a data track).
TocRow = tuple[int, int | None, int | None]


def musicbrainz_disc_id(toc: DiscToc) -> str:
    """The MusicBrainz disc ID of ``toc`` (https://musicbrainz.org/doc/Disc_ID_Calculation).

    SHA-1 of the first and last track numbers, the lead-out and 99 offsets, in
    upper-case hex, then base64 with MusicBrainz's three substitutions.
    """
    offsets = toc.offsets
    text = f"{toc.first_track:02X}{toc.last_track:02X}{toc.lead_out:08X}" + "".join(
        f"{offsets[i] if i < len(offsets) else 0:08X}" for i in range(99)
    )
    # MusicBrainz's own definition of the ID, not a security use of SHA-1.
    digest = hashlib.sha1(text.encode("ascii"), usedforsecurity=False).digest()
    encoded = base64.b64encode(digest).decode("ascii")
    return encoded.replace("+", ".").replace("/", "_").replace("=", "-")


def whole_disc_rows(
    toc: DiscToc | None, disc_track_total: int | None, ripped_disc_id: object
) -> list[TocRow] | None:
    """Every track of the disc as ``(number, start, end)``, or None. Never raises.

    None when there is no TOC, when its disc ID is not ``ripped_disc_id`` (the
    rip's own, so the scan is known to be of the same disc), or when the TOC does
    not fit inside ``disc_track_total`` (which counts a data track the TOC
    leaves out). A track number the TOC does not list gets ``None`` sectors,
    as the table already prints a data track.
    """
    if toc is None or not isinstance(ripped_disc_id, str) or not ripped_disc_id:
        return None
    if musicbrainz_disc_id(toc) != ripped_disc_id:
        return None
    total = disc_track_total or toc.last_track
    if total < toc.last_track:
        return None
    starts = [offset - LEAD_IN_SECTORS for offset in toc.offsets]
    if starts[0] < 0:
        return None
    ends = [start - 1 for start in starts[1:]] + [toc.lead_out - LEAD_IN_SECTORS - 1]
    rows: list[TocRow] = []
    for number in range(1, total + 1):
        index = number - toc.first_track
        if 0 <= index < len(starts):
            rows.append((number, starts[index], ends[index]))
        else:
            rows.append((number, None, None))
    return rows
