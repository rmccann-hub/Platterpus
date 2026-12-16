# SPDX-License-Identifier: GPL-3.0-only
"""What CTDB's albums would put in the track table, and which cover is offered (TASKS R209).

The rules are CUETools' own (``ctdb_metadata_offer.py`` cites each line): tracks
by position when the album lists at least the disc's; a track's artist its own,
else the album's; a primary cover first. The live answer for the reference disc
(``tests/fixtures/ctdb_metadata_police_classics_default.xml``) is the input
wherever a real one serves.
"""

from __future__ import annotations

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.ctdb.metadata import (
    CtdbAlbum,
    CtdbCover,
    CtdbMetadata,
    CtdbTrack,
    parse_metadata,
)
from platterpus.ctdb_metadata_offer import choice_for, cover_offer, offer_from_ctdb

_LIVE = parse_metadata(
    (
        Path(__file__).parent / "fixtures" / "ctdb_metadata_police_classics_default.xml"
    ).read_bytes()
)
_MBID = "3d1714e9-ab29-32f8-a3ca-5d5c7cbcfdad"


def _album(
    tracks: tuple[CtdbTrack, ...] = (),
    covers: tuple[CtdbCover, ...] = (),
    *,
    source: str = "discogs",
    artist: str = "Album Artist",
    title: str = "Album",
) -> CtdbAlbum:
    return CtdbAlbum(
        source=source,
        source_id="42",
        artist=artist,
        title=title,
        year="1999",
        barcode="",
        tracks=tracks,
        covers=covers,
    )


def _cover(name: str, primary: bool = False) -> CtdbCover:
    return CtdbCover(
        f"https://coverartarchive.org/release/{_MBID}/{name}.jpg", "", primary
    )


def test_the_live_answer_fills_every_track_of_the_reference_disc() -> None:
    offer = offer_from_ctdb(_LIVE, 14)
    assert offer is not None and len(offer.choices) == 4
    first = offer.choices[0]
    assert first.fits and first.titled == 14
    assert (first.album_artist, first.album_title, first.year) == (
        "The Police",
        "Every Breath You Take: The Classics",
        "1986",
    )
    assert first.tracks[0].title == "Roxanne"
    assert first.tracks[0].artist_credit == "The Police"  # the album's, per CUETools
    assert first.label() == (
        "The Police – Every Breath You Take: The Classics (1986), "
        f"from MusicBrainz {_MBID}"
    )
    assert "4 albums" in offer.summary() and "MusicBrainz" in offer.summary()


def test_a_track_artist_of_its_own_is_kept() -> None:
    album = _album((CtdbTrack("One", "Guest"), CtdbTrack("Two", "")))
    rows = choice_for(album, 2).tracks
    assert [(r.title, r.artist_credit) for r in rows] == [
        ("One", "Guest"),
        ("Two", "Album Artist"),
    ]


def test_an_album_listing_fewer_tracks_gives_no_titles_and_says_so() -> None:
    choice = choice_for(_album((CtdbTrack("One", ""),)), 2)
    assert not choice.fits and choice.titled == 0
    assert [r.title for r in choice.tracks] == ["Track 01", "Track 02"]
    assert "lists 1 tracks, so no titles are used" in choice.label()


def test_an_album_listing_more_tracks_gives_the_first_ones() -> None:
    album = _album(tuple(CtdbTrack(f"T{n}", "") for n in range(1, 4)))
    choice = choice_for(album, 2)
    assert choice.fits and [r.title for r in choice.tracks] == ["T1", "T2"]


def test_a_blank_album_becomes_the_unknown_rips_placeholders() -> None:
    choice = choice_for(_album((CtdbTrack("", ""),), artist="", title=""), 1)
    assert (choice.album_artist, choice.album_title) == (
        "Unknown Artist",
        "Unknown Album",
    )
    assert choice.tracks[0].title == "Track 01"


def test_no_offer_without_an_answer_or_a_disc() -> None:
    assert offer_from_ctdb(CtdbMetadata(error="no network"), 14) is None
    assert offer_from_ctdb(CtdbMetadata(), 14) is None  # answered, no album
    assert offer_from_ctdb(_LIVE, 0) is None
    assert offer_from_ctdb(_LIVE, True) is None
    assert offer_from_ctdb("not an answer", 14) is None


def test_the_cover_is_the_first_fitting_albums_primary() -> None:
    offer = cover_offer(_LIVE, 14)
    assert offer is not None
    assert offer.album.source_id == _MBID
    assert offer.cover.primary and offer.cover.url.endswith("/5376473725.jpg")
    assert offer.describe() == (
        f"MusicBrainz release {_MBID} (The Police – Every Breath You Take: The Classics)"
    )


def test_the_applied_albums_cover_comes_first() -> None:
    applied = _LIVE.albums[2]
    offer = cover_offer(_LIVE, 14, applied=applied)
    assert offer is not None and offer.album is applied


def test_no_cover_from_an_album_that_does_not_fit_the_disc() -> None:
    other = _album((CtdbTrack("x", ""),), (_cover("1", primary=True),))
    assert cover_offer(CtdbMetadata(albums=(other,)), 14) is None


def test_without_a_primary_cover_the_first_is_offered() -> None:
    album = _album((CtdbTrack("x", ""),), (_cover("1"), _cover("2")))
    offer = cover_offer(CtdbMetadata(albums=(album,)), 1)
    assert offer is not None and offer.cover.url.endswith("/1.jpg")


@settings(max_examples=200, deadline=None)
@given(st.integers(min_value=-5, max_value=120), st.booleans())
def test_the_offer_never_raises_for_any_track_count(count: int, applied: bool) -> None:
    offer = offer_from_ctdb(_LIVE, count)
    cover = cover_offer(_LIVE, count, applied=_LIVE.albums[0] if applied else None)
    if offer is not None:
        assert all(len(choice.tracks) == count for choice in offer.choices)
    if not 1 <= count <= 99:
        assert offer is None and cover is None
