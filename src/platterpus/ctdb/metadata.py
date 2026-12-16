# SPDX-License-Identifier: GPL-3.0-only
"""CTDB's album details and cover links for a disc, read safely (TASKS R209).

**Why.** CUERipper and EAC's CTDB plugin take album details from MusicBrainz,
Discogs and freedb THROUGH the CUETools database (``docs/eac-parity.md`` Part H,
H.5 to H.7). We already ask CTDB about every rip, so when MusicBrainz has no
release for a disc, or the Cover Art Archive has no cover for the release chosen,
CTDB's answer is a second opinion. This module only READS that answer; what is
offered, and when, is ``ctdb_metadata_offer.py`` and the window's.

**The protocol, each fact with where it was read.** CUETools is
``gchudov/cuetools.net`` at commit ``f2ec33486c23``; the server is the
``cuetools-database`` repository the CTDB wiki names (LGPL), as Google Code's
archive keeps it (files dated 2016-03-18):

* A lookup asks for album details with ``metadata=fast|default|extensive``
  (``CUETools.CTDB/CUEToolsDB.cs:82``; the levels, ``CTDBMetadataSearch.cs:5-8``),
  and with ``ctdb=0`` for no checksum entries (``CUEToolsDB.cs:80``; the server,
  ``lookup2.php:34,41``). That pair is how the EAC plugin and CUETools ask for
  album details alone (``CUETools.CTDB.EACPlugin/FormMetadata.cs:67-68``,
  ``CUETools.Processor/CUESheet.cs:896``).
* ``default`` is CUETools' own default (``CUETools.Processor/CUEConfigAdvanced.cs:102``,
  ``CUETools.CTDB.EACPlugin/Options.cs:53``). The server asks MusicBrainz by the
  exact TOC first, then MusicBrainz by a near TOC, Discogs, freedb and
  MusicBrainz's CD stubs, stopping at the first that answers
  (``lookup2.php:14-19,62-77``).
* The answer is ``<ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#">`` holding
  ``<metadata>`` elements (``CUETools.CTDB.Types/CTDBResponse.cs:7,37-38``): the
  attributes ``source``, ``id``, ``artist``, ``album``, ``year``, ``barcode``
  and ``relevance`` (among others), and the children ``track``
  (``name``, ``artist``) and ``coverart`` (``uri``, ``uri150``, ``primary``)
  (``CTDBResponseMeta.cs:56-87``, ``CTDBResponseMetaTrack.cs:20-23``,
  ``CTDBResponseMetaImage.cs:22-31``; ``lookup2.php:149-187``). Sources are
  ``musicbrainz``, ``discogs``, ``cdstub`` and ``freedb``, sorted in that order
  (``phpctdb/ctdb.php:584``). A track's ``artist`` is left out when it is the
  album's (``lookup2.php:145-146``), which is why CUETools fills it from the
  album (``CUETools.Processor/CUEMetadata.cs:313``).
* Cover links: the Cover Art Archive's for a MusicBrainz release
  (``ctdb.php:910-913``), Discogs' (``ctdb.php:542-545``) and Amazon's
  (``ctdb.php:933-936``). **Measured on the live server, 2026-12-16 03:21 UTC**
  (``tests/fixtures/ctdb_metadata_police_classics_*.xml``): all 26 cover links
  were the Cover Art Archive's, and the Discogs and freedb albums carried none.
  So only Cover Art Archive links are kept (:func:`archive_image_url`): a link in
  the answer is an instruction from a server, and following any host it names is
  how a plain-HTTP answer could point us at a machine on the user's own network
  (``ctdb/metadata_checks.py``, where every field's check lives).

**Everything in the answer is external input** (Critical rule 12). Each text is
kept only when it has no control character and is no longer than
``metadata_checks.MAX_TEXT``; a year must be four digits, a barcode 8 to 14 digits (the live
answer carried ``314540380201%F``). A refused track title is blanked, never
dropped: titles are matched to tracks by position. Each refusal is a note the
caller logs. :func:`parse_metadata` never raises (a hypothesis property in
``tests/test_ctdb_metadata.py``).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Final

from platterpus.ctdb.metadata_checks import UUID, archive_image_url, clean_text

#: The sources CTDB names, in its own order (``phpctdb/ctdb.php:584``).
SOURCES: Final[tuple[str, ...]] = ("musicbrainz", "discogs", "cdstub", "freedb")

#: How each source is named to a person.
SOURCE_NAMES: Final[dict[str, str]] = {
    "musicbrainz": "MusicBrainz",
    "discogs": "Discogs",
    "cdstub": "a MusicBrainz CD stub",
    "freedb": "freedb",
}

#: The most albums read from one answer (the extensive live answer had 25).
MAX_ALBUMS: Final[int] = 50

#: A Red Book disc has at most 99 tracks; an album listing more is not read.
MAX_TRACKS: Final[int] = 99

#: The most cover links kept per album (the live answer's largest had 13).
MAX_COVERS: Final[int] = 30

#: Each source's ID: a MusicBrainz release UUID, a Discogs release number, a
#: freedb ``category/discid`` (``ctdb.php:310``), a CD stub's ``[A-Za-z0-9._-]``.
_SOURCE_IDS: Final[dict[str, re.Pattern[str]]] = {
    "musicbrainz": UUID,
    "discogs": re.compile(r"[0-9]{1,12}", re.ASCII),
    "freedb": re.compile(r"[a-z]{1,16}/[0-9a-f]{8}", re.ASCII),
    "cdstub": re.compile(r"[A-Za-z0-9._-]{1,64}", re.ASCII),
}

_YEAR: Final[re.Pattern[str]] = re.compile(r"[12][0-9]{3}", re.ASCII)
_BARCODE: Final[re.Pattern[str]] = re.compile(r"[0-9]{8,14}", re.ASCII)
_RELEVANCE: Final[re.Pattern[str]] = re.compile(r"[0-9]{1,3}", re.ASCII)


@dataclass(frozen=True)
class CtdbCover:
    """One cover image CTDB names for an album: an https Cover Art Archive link."""

    url: str
    thumbnail_url: str
    primary: bool


@dataclass(frozen=True)
class CtdbTrack:
    """One track's title and artist; ``artist`` is "" when it is the album's."""

    title: str
    artist: str


@dataclass(frozen=True)
class CtdbAlbum:
    """One album CTDB offers for the disc, every field checked (see the docstring).

    ``source`` is one of :data:`SOURCES`; ``source_id`` is "" when the answer's
    did not have the source's form; ``relevance`` (a near match's 0 to 100
    score) is ``None`` when CTDB gave none, as it does for an exact match.
    """

    source: str
    source_id: str
    artist: str
    title: str
    year: str
    barcode: str
    tracks: tuple[CtdbTrack, ...]
    covers: tuple[CtdbCover, ...]
    relevance: int | None = None

    @property
    def source_name(self) -> str:
        """The source as a person reads it (``Discogs``, not ``discogs``)."""
        return SOURCE_NAMES.get(self.source, self.source)


@dataclass(frozen=True)
class CtdbMetadata:
    """CTDB's album details for a disc, or why there are none.

    ``error`` is "" when CTDB answered, with albums or without (a 404 is an
    answer: CTDB has no album for the disc). Otherwise it says why it could not
    be asked or read, and ``albums`` is empty. ``notes`` are what was refused, each
    with its reason, for the log.
    """

    albums: tuple[CtdbAlbum, ...] = ()
    error: str = ""
    notes: tuple[str, ...] = ()

    @property
    def answered(self) -> bool:
        """True when CTDB answered (even "no album"); False when it was not read."""
        return not self.error


def _local(tag: object) -> str:
    """An element's tag without its namespace (``{ns}metadata`` → ``metadata``)."""
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _covers(element: ET.Element, notes: list[str], label: str) -> tuple[CtdbCover, ...]:
    """The album's cover links that are the Cover Art Archive's; others noted."""
    covers: list[CtdbCover] = []
    for child in element:
        if _local(child.tag) != "coverart":
            continue
        url = archive_image_url(child.get("uri"))
        if not url:
            notes.append(f"{label}: a cover link that is not the Cover Art Archive's")
            continue
        if len(covers) >= MAX_COVERS:
            notes.append(f"{label}: more than {MAX_COVERS} covers; the rest not read")
            break
        primary = (child.get("primary") or "").strip().lower() in ("1", "true")
        covers.append(CtdbCover(url, archive_image_url(child.get("uri150")), primary))
    return tuple(covers)


def _tracks(element: ET.Element, notes: list[str], label: str) -> tuple[CtdbTrack, ...]:
    """The album's tracks in order; a refused title or artist is blanked, not dropped."""
    found = [child for child in element if _local(child.tag) == "track"]
    if len(found) > MAX_TRACKS:
        notes.append(f"{label}: it lists {len(found)} tracks, more than a CD holds")
        return ()
    tracks: list[CtdbTrack] = []
    for number, child in enumerate(found, start=1):
        title = clean_text(child.get("name"))
        artist = clean_text(child.get("artist"))
        if title is None or artist is None:
            notes.append(f"{label}: track {number}'s text was refused")
        tracks.append(CtdbTrack(title or "", artist or ""))
    return tuple(tracks)


def _album(element: ET.Element, notes: list[str]) -> CtdbAlbum | None:
    """One ``<metadata>`` element as a :class:`CtdbAlbum`, or None (noted)."""
    source = (element.get("source") or "").strip()
    if source not in SOURCES:
        notes.append(f"an album from an unknown source {source[:40]!r} was not read")
        return None
    raw_id = (element.get("id") or "").strip()
    source_id = raw_id if _SOURCE_IDS[source].fullmatch(raw_id) else ""
    label = f"{SOURCE_NAMES[source]} {source_id or '(no usable ID)'}"
    artist = clean_text(element.get("artist"))
    title = clean_text(element.get("album"))
    if artist is None or title is None:
        notes.append(f"{label}: its artist or album text was refused")
        return None
    year_text = (element.get("year") or "").strip()
    barcode_text = (element.get("barcode") or "").strip()
    if barcode_text and _BARCODE.fullmatch(barcode_text) is None:
        notes.append(
            f"{label}: its barcode {barcode_text[:40]!r} is not 8 to 14 digits"
        )
    return CtdbAlbum(
        source=source,
        source_id=source_id,
        artist=artist,
        title=title,
        year=year_text if _YEAR.fullmatch(year_text) else "",
        barcode=barcode_text if _BARCODE.fullmatch(barcode_text) else "",
        tracks=_tracks(element, notes, label),
        covers=_covers(element, notes, label),
        relevance=_relevance(element.get("relevance")),
    )


def _relevance(value: str | None) -> int | None:
    """CTDB's 0-100 match score for a fuzzy find (``lookup2.php:166``), or None."""
    if value is None or _RELEVANCE.fullmatch(value.strip()) is None:
        return None
    score = int(value.strip())
    return score if score <= 100 else None


def parse_metadata(raw: object) -> CtdbMetadata:
    """CTDB's ``lookup2.php`` answer as a :class:`CtdbMetadata`. Never raises.

    Bytes that are not XML read as "not read" with the parser's reason, never as
    "no album": the two are different facts, and only the second is CTDB's.
    """
    if not isinstance(raw, (bytes, bytearray)):
        return CtdbMetadata(error="CTDB's answer was not bytes")
    try:
        root = ET.fromstring(bytes(raw))  # noqa: S314 — stdlib expat >= 2.4.1 refuses entity-expansion bombs and ElementTree never resolves external entities; defusedxml would be a new dependency
    except (ET.ParseError, LookupError, ValueError) as exc:
        # LookupError: an XML declaration naming an encoding Python does not
        # know (``encoding="x-bogus"``) raises it, not ParseError.
        return CtdbMetadata(error=f"CTDB's answer could not be read as XML ({exc})")
    if _local(root.tag) != "ctdb":
        top = _local(root.tag)[:40]
        return CtdbMetadata(error=f"CTDB's answer is not a <ctdb> document ({top!r})")
    notes: list[str] = []
    albums: list[CtdbAlbum] = []
    for element in root:
        if _local(element.tag) != "metadata":
            continue
        if len(albums) >= MAX_ALBUMS:
            notes.append(f"more than {MAX_ALBUMS} albums; the rest not read")
            break
        album = _album(element, notes)
        if album is not None:
            albums.append(album)
    return CtdbMetadata(albums=tuple(albums), notes=tuple(notes))
