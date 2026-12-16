# SPDX-License-Identifier: GPL-3.0-only
"""What CTDB's album details would put in the track table, and which cover it offers.

**The decisions this module makes (TASKS R209).** When MusicBrainz has no release
for the disc, the unknown-album offer can also show CTDB's albums for it
(``ctdb/metadata.py`` reads them): each becomes a :class:`CtdbAlbumChoice` with
the rows it would put in the table. When the Cover Art Archive has no cover for
the release chosen, or no release is chosen, :func:`cover_offer` picks the
cover CTDB's answer would give. Nothing here decides WHETHER: the person picks an
album in the dialog and ticks a box, or presses *Use CTDB's cover*.

**Why only after MusicBrainz** (Critical rule 5): MusicBrainz is asked first,
through ``MusicBrainzClient``; CTDB is asked only when it said "no release" or
its cover archive had none. CTDB's albums can themselves come from MusicBrainz,
found by a near TOC the disc-ID lookup does not use (``lookup2.php:66-67``).

**The rules, each with its reason:**

* **Tracks by position, CUETools' rule** (``CUETools.Processor/CUEMetadata.cs:306-316``):
  an album listing at least the disc's tracks gives the first that many titles;
  one listing fewer gives none (CUETools leaves the titles alone then), and the
  choice says so. Our TOC is the audio tracks only, so no data track shifts them.
* **A track's artist is its own, else the album's** (``CUEMetadata.cs:313``): CTDB
  leaves it out when it equals the album's (``lookup2.php:145-146``).
* **A blank field becomes the unknown rip's placeholder** (``cd_text_offer.py``'s
  words), so the table shows what lands on disk.
* **The cover**: a primary cover first, as CUERipper's and the EAC plugin's
  default (``CUERipper/frmCUERipper.cs:1728``, ``Options.cs:86``), from the album
  the person applied when there is one, else the first album with one that fits
  the disc, in CTDB's own order (``phpctdb/ctdb.php:582-600``: source, then score).

Pure, Qt-free, never raises: ``tests/test_ctdb_metadata_offer.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus.adapters.musicbrainz_client import TrackSummary
from platterpus.cd_text_offer import UNKNOWN_ALBUM, UNKNOWN_ARTIST
from platterpus.ctdb.metadata import CtdbAlbum, CtdbCover, CtdbMetadata

#: A Red Book disc holds at most 99 tracks.
_MAX_TRACKS: Final[int] = 99


@dataclass(frozen=True)
class CtdbAlbumChoice:
    """One CTDB album as the table would hold it.

    ``tracks`` is one row per track on the disc, numbered from 1; ``titled``
    counts the rows whose title came from CTDB (0 when the album lists fewer
    tracks than the disc has).
    """

    album: CtdbAlbum
    album_artist: str
    album_title: str
    year: str
    tracks: tuple[TrackSummary, ...]
    titled: int

    @property
    def fits(self) -> bool:
        """True when the album lists at least the disc's tracks (titles are used)."""
        return len(self.album.tracks) >= len(self.tracks)

    def label(self) -> str:
        """One line for the dialog's list: who, what, when, and from where."""
        album = self.album
        when = f" ({album.year})" if album.year else ""
        source = album.source_name + (f" {album.source_id}" if album.source_id else "")
        near = (
            f", a near match scored {album.relevance} of 100"
            if album.relevance is not None
            else ""
        )
        fit = (
            ""
            if self.fits
            else f"; it lists {len(album.tracks)} tracks, so no titles are used"
        )
        return (
            f"{self.album_artist} – {self.album_title}{when}, from {source}{near}{fit}"
        )


@dataclass(frozen=True)
class CtdbMetadataOffer:
    """CTDB's albums for a disc MusicBrainz does not know, in CTDB's order."""

    choices: tuple[CtdbAlbumChoice, ...]

    def summary(self) -> str:
        """One plain sentence for the dialog."""
        count = len(self.choices)
        sources = sorted({choice.album.source_name for choice in self.choices})
        albums = "an album" if count == 1 else f"{count} albums"
        return (
            f"The CUETools database (CTDB) has {albums} for this disc, from "
            f"{', '.join(sources)}. Pick one to fill the track list from it."
        )


@dataclass(frozen=True)
class CtdbCoverOffer:
    """The front cover CTDB's answer offers, and the album it is the cover of."""

    album: CtdbAlbum
    cover: CtdbCover

    def describe(self) -> str:
        """Where the cover is from, for the panel and the log."""
        source = self.album.source_name
        if self.album.source_id:
            source = f"{source} release {self.album.source_id}"
        return f"{source} ({self.album.artist} – {self.album.title})"


def choice_for(album: CtdbAlbum, num_tracks: int) -> CtdbAlbumChoice:
    """``album`` as rows for a disc of ``num_tracks`` tracks (1 to 99)."""
    album_artist = album.artist or UNKNOWN_ARTIST
    use_titles = len(album.tracks) >= num_tracks
    rows: list[TrackSummary] = []
    titled = 0
    for number in range(1, num_tracks + 1):
        track = album.tracks[number - 1] if use_titles else None
        title = track.title if track is not None else ""
        titled += bool(title)
        artist = track.artist if track is not None and track.artist else ""
        rows.append(
            TrackSummary(
                number=number,
                title=title or f"Track {number:02d}",
                artist_credit=artist or album_artist,
            )
        )
    return CtdbAlbumChoice(
        album=album,
        album_artist=album_artist,
        album_title=album.title or UNKNOWN_ALBUM,
        year=album.year,
        tracks=tuple(rows),
        titled=titled,
    )


def _disc_tracks(num_tracks: object) -> int:
    """``num_tracks`` when it is a disc's track count (1 to 99), else 0."""
    if isinstance(num_tracks, bool) or not isinstance(num_tracks, int):
        return 0
    return num_tracks if 1 <= num_tracks <= _MAX_TRACKS else 0


def offer_from_ctdb(metadata: object, num_tracks: object) -> CtdbMetadataOffer | None:
    """The albums ``metadata`` offers for a disc of ``num_tracks``, or None.

    None when CTDB was not read, has no album, the track count is not a disc's,
    or no album gives anything a placeholder would not. Never raises.
    """
    count = _disc_tracks(num_tracks)
    if not isinstance(metadata, CtdbMetadata) or not metadata.answered or not count:
        return None
    choices = [choice_for(album, count) for album in metadata.albums]
    useful = tuple(
        choice
        for choice in choices
        if choice.titled or choice.album.artist or choice.album.title
    )
    return CtdbMetadataOffer(useful) if useful else None


def _first_cover(album: CtdbAlbum) -> CtdbCover | None:
    """The album's primary cover, else its first; None when it has none."""
    for cover in album.covers:
        if cover.primary:
            return cover
    return album.covers[0] if album.covers else None


def cover_offer(
    metadata: object, num_tracks: object, applied: CtdbAlbum | None = None
) -> CtdbCoverOffer | None:
    """The cover CTDB's answer offers for the disc (see the docstring), or None.

    ``applied`` is the album the person filled the table from, whose cover comes
    first. Otherwise only an album that fits the disc's track count is used, so a
    cover is never taken from a different album that merely shares a TOC's
    neighbourhood. Never raises.
    """
    count = _disc_tracks(num_tracks)
    if not isinstance(metadata, CtdbMetadata) or not metadata.answered or not count:
        return None
    if isinstance(applied, CtdbAlbum):
        cover = _first_cover(applied)
        if cover is not None:
            return CtdbCoverOffer(applied, cover)
    for album in metadata.albums:
        if len(album.tracks) != count:
            continue
        cover = _first_cover(album)
        if cover is not None:
            return CtdbCoverOffer(album, cover)
    return None
