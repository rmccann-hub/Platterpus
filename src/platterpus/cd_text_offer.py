# SPDX-License-Identifier: GPL-3.0-only
"""What the disc's CD-TEXT would put in the track table, for a disc MusicBrainz does not know.

**The decision this module makes (TASKS R206).** When MusicBrainz has no release
for the disc in the drive, the window offers to rip it as an unknown album. If the
disc carries CD-TEXT (``parsers/cyanrip_cd_text.py``), that offer also proposes the
disc's own album title, artist and track titles in place of the placeholders
(``Track 01`` by ``Unknown Artist``). This module turns what cyanrip printed into
that proposal, and into the plain sentence that describes it. It decides nothing
about WHETHER to apply it: the user ticks or unticks the offer in the dialog
(``ui/unknown_album.py``), and can edit every cell afterwards.

**Why only after MusicBrainz.** Critical rule 5: the release comes from
MusicBrainz first, through ``MusicBrainzClient``. CD-TEXT is a fallback, and a
thin one (no year, no release, often no artist per track, sometimes in a character
code libcdio misreads), so it never competes with a release MusicBrainz has.

**The rules, each with its reason:**

* a field the disc does not carry falls back to the same placeholder the
  unknown-album rip writes (``ui/unknown_album.apply_track_tags``), so the table
  shows what will land on disk;
* a track's artist is its own CD-TEXT performer, else the album's, so a
  compilation's per-track performers are kept;
* with no disc-level performer, an album artist is taken from the tracks only when
  every track that names one names the same one: a single artist printed per track
  is common, and guessing among several is not ours to do. Nor when some tracks' text
  was left unread (``adapters/disc_look.py``): one track's guest is not the album's;
* tracks beyond the disc's own count (``Disc tracks:``) are ignored and logged: a
  CD-TEXT block cannot add a track the TOC does not have;
* nothing to offer (no title, no artist, on the disc or any track) is ``None``:
  an offer of placeholders is no offer.

Pure, Qt-free, never raises: ``tests/test_cd_text_offer.py``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from platterpus.adapters.disc_look import text_was_left_out
from platterpus.adapters.musicbrainz_client import TrackSummary
from platterpus.parsers.cyanrip_cd_text import CD_TEXT_PRESENT, CdText

log = logging.getLogger(__name__)

#: The placeholders the unknown-album rip writes for a blank field
#: (``ui/unknown_album.apply_track_tags``); the same words, so the table and the
#: files agree.
UNKNOWN_ARTIST: Final[str] = "Unknown Artist"
UNKNOWN_ALBUM: Final[str] = "Unknown Album"

#: A Red Book disc holds at most 99 tracks; a larger count is not a disc's.
_MAX_TRACKS: Final[int] = 99


@dataclass(frozen=True)
class CdTextOffer:
    """The tags the disc's CD-TEXT proposes, and how much of them it supplied.

    ``album_artist`` and ``album_title`` are what the table's album fields would
    hold (a placeholder where the disc gives none); ``tracks`` is one row per track
    on the disc, numbered from 1. ``titled`` counts the tracks whose title came
    from the disc, ``from_disc_album`` whether the album title did, and
    ``more_unread`` says the disc has text for tracks that were not read, which
    ``being_read`` says are being read at this moment.
    """

    album_artist: str
    album_title: str
    tracks: tuple[TrackSummary, ...]
    titled: int
    from_disc_album: bool
    more_unread: bool = False
    being_read: bool = False

    def summary(self) -> str:
        """One plain sentence for the dialog: what the disc carries, in its words.

        The disc's text is quoted as it came; the label it goes in is PlainText.
        """
        parts: list[str] = []
        if self.from_disc_album:
            parts.append(f"the album “{self.album_title}”")
        if self.album_artist != UNKNOWN_ARTIST:
            parts.append(f"by {self.album_artist}")
        album = " ".join(parts) if parts else "no album title"
        carries = f"This disc carries its own text (CD-TEXT): {album}"
        if self.more_unread and self.being_read:
            return (
                f"{carries}. Titles for {self.titled} of {len(self.tracks)} tracks are "
                "read so far. The others are being read now, and go into the list "
                "when that is done."
            )
        if self.more_unread:
            return (
                f"{carries}. It names more tracks than were read ({self.titled} of "
                f"{len(self.tracks)}); “Rescan disc” reads the others."
            )
        return f"{carries}, with titles for {self.titled} of {len(self.tracks)} tracks."


def _album_artist(cd_text: CdText, numbers: range, *, unread: bool) -> str:
    """The disc's performer, else the one performer every naming track shares."""
    if cd_text.disc.performer or unread:
        return cd_text.disc.performer
    named = {cd_text.track(n).performer for n in numbers if cd_text.track(n).performer}
    return named.pop() if len(named) == 1 else ""


def offer_from_cd_text(
    cd_text: object,
    num_tracks: object,
    *,
    every_track_read: bool = False,
    being_read: bool = False,
) -> CdTextOffer | None:
    """The offer ``cd_text`` makes for a disc of ``num_tracks`` tracks, or None.

    ``every_track_read`` says the whole disc was asked for its text, so a header that
    still counts more is a miscount and not something left to read. ``being_read`` says
    a read of every track's text is running now.

    None when CD-TEXT is not ``present``, the track count is not 1 to 99, or the
    disc gives nothing a placeholder would not (see the module docstring). Never
    raises: anything that is not a :class:`CdText` or an ``int`` reads as no offer.
    """
    if not isinstance(cd_text, CdText) or cd_text.state != CD_TEXT_PRESENT:
        return None
    if (
        not isinstance(num_tracks, int)
        or isinstance(num_tracks, bool)
        or not 1 <= num_tracks <= _MAX_TRACKS
    ):
        return None
    numbers = range(1, num_tracks + 1)
    beyond = sorted(n for n, _ in cd_text.tracks if n not in numbers)
    if beyond:
        log.info(
            "CD-TEXT names track(s) %s, beyond the disc's %d; those are ignored",
            beyond,
            num_tracks,
        )
    unread = not every_track_read and text_was_left_out(cd_text)
    album_artist = _album_artist(cd_text, numbers, unread=unread)
    rows: list[TrackSummary] = []
    titled = 0
    for n in numbers:
        block = cd_text.track(n)
        titled += bool(block.title)
        rows.append(
            TrackSummary(
                number=n,
                title=block.title or f"Track {n:02d}",
                artist_credit=block.performer or album_artist or UNKNOWN_ARTIST,
            )
        )
    gives_anything = bool(
        cd_text.disc.title
        or album_artist
        or titled
        or any(cd_text.track(n).performer for n in numbers)
    )
    if not gives_anything:
        return None
    return CdTextOffer(
        album_artist=album_artist or UNKNOWN_ARTIST,
        album_title=cd_text.disc.title or UNKNOWN_ALBUM,
        tracks=tuple(rows),
        titled=titled,
        from_disc_album=bool(cd_text.disc.title),
        more_unread=unread,
        being_read=unread and being_read,
    )
