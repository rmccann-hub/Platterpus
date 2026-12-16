# SPDX-License-Identifier: GPL-3.0-only
"""CTDB's album details: the answer's parser, its field checks, and the adapter (TASKS R209).

The two fixtures are the live server's answers for the reference disc, fetched
read-only on 2026-12-16 at 03:21 UTC with ``ctdb=0`` and ``metadata=default`` and
``metadata=extensive`` (``ctdb/metadata.py`` cites the protocol). What is held:
what each answer gives, field by field; that a refused value is a note, never an
exception or a shifted track; that a link to anywhere but the Cover Art Archive is
never kept; and that the adapter tells "CTDB has no album" (a 404, an answer)
from "CTDB could not be asked". No test reaches the network: every request goes
to a fetcher passed in, or to ``tests/conftest.py``'s offline stand-in.
"""

from __future__ import annotations

import urllib.error
from email.message import Message
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.adapters import ctdb_metadata
from platterpus.adapters.ctdb_metadata import (
    build_metadata_url,
    lookup_metadata,
    metadata_level_issue,
)
from platterpus.ctdb.metadata import CtdbMetadata, parse_metadata
from platterpus.ctdb.metadata_checks import MAX_TEXT, archive_image_url, clean_text
from platterpus.ctdb.toc import DiscToc

_FIXTURES = Path(__file__).parent / "fixtures"
_DEFAULT = (_FIXTURES / "ctdb_metadata_police_classics_default.xml").read_bytes()
_EXTENSIVE = (_FIXTURES / "ctdb_metadata_police_classics_extensive.xml").read_bytes()

#: The reference disc's TOC as the committed checksum fixture lists it.
_TOC = DiscToc(
    track_offsets=tuple(
        150 + n
        for n in (
            0,
            14487,
            28067,
            49920,
            72570,
            90642,
            109175,
            128757,
            145662,
            159237,
            178332,
            200862,
            224510,
            246527,
        )
    ),  # fmt: skip
    leadout=150 + 268707,
)

_MBID = "3d1714e9-ab29-32f8-a3ca-5d5c7cbcfdad"


def _wrap(inner: str) -> bytes:
    return (
        '<ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#">' + inner + "</ctdb>"
    ).encode()


# --- The live answers ---------------------------------------------------------


def test_the_default_answer_gives_four_musicbrainz_albums_with_their_covers() -> None:
    answer = parse_metadata(_DEFAULT)

    assert answer.answered and answer.notes == ()
    assert [a.source for a in answer.albums] == ["musicbrainz"] * 4
    first = answer.albums[0]
    assert (first.source_id, first.artist, first.title, first.year) == (
        _MBID,
        "The Police",
        "Every Breath You Take: The Classics",
        "1986",
    )
    assert first.barcode == "731454038027"
    assert len(first.tracks) == 14
    # Entities decoded; a track's artist absent when it is the album's.
    assert first.tracks[1].title == "Can't Stand Losing You"
    assert first.tracks[1].artist == ""
    # http on the wire, https kept; the primary cover first, as listed.
    assert first.covers[0].url == (
        f"https://coverartarchive.org/release/{_MBID}/5376473725.jpg"
    )
    assert first.covers[0].thumbnail_url.endswith("/5376473725-250.jpg")
    assert first.covers[0].primary is True
    assert [c.primary for c in first.covers] == [True, False, False, False]


def test_the_extensive_answer_keeps_every_source_and_notes_each_junk_barcode() -> None:
    answer = parse_metadata(_EXTENSIVE)

    sources = [a.source for a in answer.albums]
    assert (sources.count("musicbrainz"), sources.count("discogs")) == (8, 14)
    assert sources.count("freedb") == 3
    freedb = [a for a in answer.albums if a.source == "freedb"]
    assert freedb[0].source_id == "rock/e20dfe0e"
    assert freedb[0].relevance == 100
    # Discogs and freedb albums carried no cover in 2026: none invented.
    assert all(not a.covers for a in answer.albums if a.source != "musicbrainz")
    # `314540380201%F`, `none` and `D103515` are not barcodes: dropped, each noted.
    junk = [a for a in answer.albums if a.source_id == "600337"]
    assert junk[0].barcode == ""
    assert sum("barcode" in note for note in answer.notes) == 4


# --- Refusals -----------------------------------------------------------------


def test_a_refused_title_is_blanked_so_later_tracks_keep_their_places() -> None:
    answer = parse_metadata(
        _wrap(
            '<metadata source="musicbrainz" id="x" artist="A" album="B">'
            '<track name="One" /><track name="Two&#9;Tab" /><track name="Three" />'
            "</metadata>"
        )
    )
    (album,) = answer.albums
    assert [t.title for t in album.tracks] == ["One", "", "Three"]
    assert album.source_id == ""  # "x" is not a MusicBrainz ID
    assert any("track 2" in note for note in answer.notes)


def test_an_album_whose_own_title_is_refused_is_not_offered() -> None:
    answer = parse_metadata(
        _wrap(
            '<metadata source="discogs" id="1" artist="A" album="' + "x" * 301 + '" />'
        )
    )
    assert answer.albums == ()
    assert answer.answered  # CTDB answered; one album was refused
    assert any("refused" in note for note in answer.notes)


def test_an_unknown_source_is_not_read() -> None:
    answer = parse_metadata(_wrap('<metadata source="evil" artist="A" album="B" />'))
    assert answer.albums == ()
    assert any("unknown source" in note for note in answer.notes)


@pytest.mark.parametrize(
    "link",
    [
        "http://192.168.1.1/release/x.jpg",
        "file:///etc/passwd",
        "http://coverartarchive.org.evil.example/release/"
        "3d1714e9-ab29-32f8-a3ca-5d5c7cbcfdad/1.jpg",
        "https://api.discogs.com/images/R-1.jpg",
        f"http://coverartarchive.org/release/{_MBID}/1.jpg?x=1",
        f"http://coverartarchive.org/release/{_MBID}/../1.jpg",
    ],
)
def test_a_cover_link_that_is_not_the_archives_is_never_kept(link: str) -> None:
    answer = parse_metadata(
        _wrap(
            f'<metadata source="musicbrainz" id="{_MBID}" artist="A" album="B">'
            f'<coverart uri="{link}" primary="1" /></metadata>'
        )
    )
    assert answer.albums[0].covers == ()
    assert archive_image_url(link) == ""


def test_clean_text_refuses_control_characters_and_overlong_values() -> None:
    assert clean_text(None) == ""
    assert clean_text("  Roxanne ") == "Roxanne"
    assert clean_text("a\nb") is None
    assert clean_text("a\x85b") is None  # C1 NEXT LINE
    assert clean_text("x" * MAX_TEXT) == "x" * MAX_TEXT
    assert clean_text("x" * (MAX_TEXT + 1)) is None
    assert clean_text(7) is None


@pytest.mark.parametrize(
    "raw",
    [
        b"not xml at all",
        b'<?xml version="1.0" encoding="x-bogus"?><ctdb/>',
        b"<html><body>Invalid arguments</body></html>",
    ],
)
def test_an_unreadable_answer_is_not_read_never_no_album(raw: bytes) -> None:
    answer = parse_metadata(raw)
    assert not answer.answered
    assert answer.error and answer.albums == ()


@settings(max_examples=300, deadline=None)
@given(st.binary(max_size=2000))
def test_parse_metadata_never_raises_on_any_bytes(raw: bytes) -> None:
    assert isinstance(parse_metadata(raw), CtdbMetadata)


_ATTR = st.text(max_size=40)


@settings(max_examples=300, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.sampled_from(["musicbrainz", "discogs", "freedb", "cdstub", "x"]),
            _ATTR,
            _ATTR,
            _ATTR,
            st.lists(_ATTR, max_size=5),
            st.lists(_ATTR, max_size=3),
        ),
        max_size=4,
    )
)
def test_parse_metadata_never_raises_on_any_shaped_answer(
    albums: list[tuple[str, str, str, str, list[str], list[str]]],
) -> None:
    from xml.sax.saxutils import quoteattr

    parts = []
    for source, ident, artist, year, tracks, covers in albums:
        inner = "".join(f"<track name={quoteattr(t)} />" for t in tracks)
        inner += "".join(
            f"<coverart uri={quoteattr(c)} primary={quoteattr(c)} />" for c in covers
        )
        parts.append(
            f"<metadata source={quoteattr(source)} id={quoteattr(ident)} "
            f"artist={quoteattr(artist)} album={quoteattr(artist)} "
            f"year={quoteattr(year)} barcode={quoteattr(year)} "
            f"relevance={quoteattr(year)}>{inner}</metadata>"
        )
    raw = _wrap("".join(parts))
    answer = parse_metadata(raw)
    for album in answer.albums:
        assert all(
            cover.url.startswith("https://coverartarchive.org/")
            for cover in album.covers
        )
        assert all(clean_text(track.title) == track.title for track in album.tracks)


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=300))
def test_the_field_checks_never_raise(text: str) -> None:
    clean_text(text)
    assert archive_image_url(text) in ("",) or archive_image_url(text).startswith(
        "https://coverartarchive.org/release/"
    )


# --- The adapter ----------------------------------------------------------------


def test_the_request_asks_for_album_details_only_at_cuetools_default_level() -> None:
    url = build_metadata_url(_TOC)
    assert url.startswith("http://db.cuetools.net/lookup2.php?")
    for part in ("version=3", "ctdb=0", "fuzzy=0", "metadata=default"):
        assert part in url
    # The same toc= the checksum lookup sends (lead-in relative, ':'-joined).
    assert "toc=0%3A14487%3A28067" in url and url.endswith("%3A268707")


def test_a_level_ctdb_does_not_know_is_refused_before_any_request() -> None:
    assert metadata_level_issue("default") == ""
    assert metadata_level_issue("none")  # asks for nothing; not ours to send
    with pytest.raises(ValueError, match="level"):
        build_metadata_url(_TOC, "everything")
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        return b""

    answer = lookup_metadata(_TOC, "everything", fetcher=fetch)
    assert asked == [] and not answer.answered


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("http://x", code, "status", Message(), None)


def test_a_404_is_ctdbs_answer_no_album_not_a_failure() -> None:
    def fetch(url: str) -> bytes:
        raise _http_error(404)

    answer = lookup_metadata(_TOC, fetcher=fetch)
    assert answer.answered and answer.albums == ()


def test_a_refusal_is_not_retried_and_says_its_status() -> None:
    asked: list[str] = []

    def fetch(url: str) -> bytes:
        asked.append(url)
        raise _http_error(400)

    answer = lookup_metadata(_TOC, fetcher=fetch)
    assert len(asked) == 1
    assert not answer.answered and "HTTP 400" in answer.error


def test_a_server_failure_is_retried_once_then_answered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ctdb_metadata, "RETRY_BACKOFFS_S", (0.0, 0.0))
    replies: list[Exception | bytes] = [_http_error(503), _DEFAULT]

    def fetch(url: str) -> bytes:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    answer = lookup_metadata(_TOC, fetcher=fetch)
    assert answer.answered and len(answer.albums) == 4


def test_no_network_reads_as_not_asked_with_the_reason(
    ctdb_metadata_requests: list[str],
) -> None:
    """The conftest stand-in: what a machine with no network meets, recorded."""
    answer = lookup_metadata(_TOC)
    assert not answer.answered
    assert "could not be reached" in answer.error
    assert len(ctdb_metadata_requests) == 2  # both attempts, neither sent
    assert "ctdb=0" in ctdb_metadata_requests[0]


def test_an_oversized_answer_is_not_read() -> None:
    answer = lookup_metadata(
        _TOC, fetcher=lambda url: b"x" * (ctdb_metadata.MAX_ANSWER_BYTES + 1)
    )
    assert not answer.answered and "over" in answer.error
