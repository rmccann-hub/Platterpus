"""What a person types to find a release by hand is checked at the boundary (TASKS R207).

``release_query.py``: artist and album words, a MusicBrainz release link or ID,
and a barcode with its check digit. Each refusal is a specific sentence, logged;
nothing raises, on any text.
"""

from __future__ import annotations

import logging

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.release_query import (
    MAX_LINK_CHARS,
    MAX_WORDS_CHARS,
    Barcode,
    Rejected,
    ReleaseLink,
    TextSearch,
    read_barcode,
    read_release_link,
    read_text_search,
)

_MBID = "a1b2c3d4-e5f6-4789-8abc-def012345678"


# --- Links -------------------------------------------------------------------


@pytest.mark.parametrize(
    "pasted",
    [
        _MBID,
        "A1B2C3D4-E5F6-4789-8ABC-DEF012345678",  # upper case
        f"  {_MBID}  ",
        f"https://musicbrainz.org/release/{_MBID}",
        f"http://musicbrainz.org/release/{_MBID}",
        f"musicbrainz.org/release/{_MBID}",
        f"https://www.musicbrainz.org/release/{_MBID}",
        f"https://beta.musicbrainz.org/release/{_MBID}",
        f"https://MusicBrainz.org/release/{_MBID}/discids",
        f"https://musicbrainz.org/release/{_MBID}?tab=1#tracks",
    ],
)
def test_a_release_link_or_id_names_its_release(pasted: str) -> None:
    assert read_release_link(pasted) == ReleaseLink(mbid=_MBID)


@pytest.mark.parametrize(
    ("pasted", "words"),
    [
        ("", "Paste the address"),
        ("   ", "Paste the address"),
        (f"https://musicbrainz.org/release-group/{_MBID}", "release group"),
        (f"https://musicbrainz.org/artist/{_MBID}", "an artist"),
        (f"https://musicbrainz.org/recording/{_MBID}", "a recording"),
        ("https://musicbrainz.org/release/", "no release ID"),
        ("https://musicbrainz.org/release/not-an-id", "no release ID"),
        (f"https://www.discogs.com/release/{_MBID}", "Discogs"),
        (f"https://example.com/release/{_MBID}", "example.com"),
        (f"ftp://musicbrainz.org/release/{_MBID}", "not a web address"),
        (f"https://musicbrainz.org/release/{_MBID}\nmore", "no spaces"),
        ("http://[", "not a web address"),
        ("x" * (MAX_LINK_CHARS + 1), "too long"),
        (None, "Paste a MusicBrainz release link"),
    ],
)
def test_a_link_that_names_no_release_is_refused_in_words(
    pasted: object, words: str
) -> None:
    result = read_release_link(pasted)
    assert isinstance(result, Rejected), result
    assert words in result.reason, result.reason


def test_a_refusal_is_logged_with_a_bounded_copy(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="platterpus.release_query")
    read_release_link("https://elsewhere.invalid/" + "x" * 500)
    (record,) = [r for r in caplog.records if "refused" in r.getMessage()]
    # The copy is the input's start: a run of the padding is there, bounded.
    # (Checked by the padding, not by a host-name substring, which CodeQL's
    # URL-sanitisation rule reads as a URL check; the production check parses
    # the host, `release_query.read_release_link`.)
    assert "x" * 20 in record.getMessage()
    assert len(record.getMessage()) < 400  # 80 characters of the input, not 520


# --- Barcodes ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "kind", "forms"),
    [
        ("724384260927", "UPC-A", ("724384260927", "0724384260927")),
        ("0724384260927", "EAN-13", ("0724384260927", "724384260927")),
        ("5012345678900", "EAN-13", ("5012345678900",)),
        ("0 724384 260927", "EAN-13", ("0724384260927", "724384260927")),
        ("7-24384-26092-7", "UPC-A", ("724384260927", "0724384260927")),
        ("96385074", "EAN-8", ("96385074",)),
    ],
)
def test_a_barcode_with_a_right_check_digit_is_taken_with_its_forms(
    typed: str, kind: str, forms: tuple[str, ...]
) -> None:
    result = read_barcode(typed)
    assert isinstance(result, Barcode), result
    assert result.kind == kind
    assert result.search_forms == forms


@pytest.mark.parametrize(
    ("typed", "words"),
    [
        ("", "Type the digits"),
        ("724384260928", "need 7"),  # the check digit is 7
        ("5012345678901", "need 0"),
        ("12345", "5 digits"),
        ("12345678901234", "14 digits"),
        ("72438426092A", "'A'"),
        ("７２４３８４２６０９２７", "digits only"),  # full-width digits are not ASCII
        (None, "Type the digits"),
    ],
)
def test_a_wrong_barcode_is_refused_saying_what_is_wrong(
    typed: object, words: str
) -> None:
    result = read_barcode(typed)
    assert isinstance(result, Rejected), result
    assert words in result.reason, result.reason


# --- Words ---------------------------------------------------------------------


def test_search_words_are_tidied_and_one_may_be_empty() -> None:
    assert read_text_search("  The   Band ", "") == TextSearch("The Band", "")
    assert read_text_search("", "Music from Big Pink") == TextSearch(
        "", "Music from Big Pink"
    )


@pytest.mark.parametrize(
    ("artist", "title", "words"),
    [
        ("", "  ", "Type an artist, an album, or both"),
        ("Band\tName", "", "control character"),
        ("", "line\nbreak", "control character"),
        ("A" * (MAX_WORDS_CHARS + 1), "", f"at most {MAX_WORDS_CHARS}"),
        (None, "x", "Type an artist"),
    ],
)
def test_search_words_that_cannot_be_searched_are_refused(
    artist: object, title: object, words: str
) -> None:
    result = read_text_search(artist, title)
    assert isinstance(result, Rejected), result
    assert words in result.reason


# --- Never raises ----------------------------------------------------------------


@settings(max_examples=300, deadline=None)
@given(text=st.one_of(st.text(max_size=300), st.none(), st.integers()))
def test_no_reader_raises_on_any_input(text: object) -> None:
    assert isinstance(read_release_link(text), ReleaseLink | Rejected)
    assert isinstance(read_barcode(text), Barcode | Rejected)
    assert isinstance(read_text_search(text, text), TextSearch | Rejected)


@settings(max_examples=200, deadline=None)
@given(digits=st.text(alphabet="0123456789", min_size=7, max_size=12))
def test_every_taken_barcode_has_a_right_check_digit(digits: str) -> None:
    """The oracle: a barcode is taken exactly when its last digit is GS1's."""
    result = read_barcode(digits)
    if len(digits) not in (8, 12, 13):
        assert isinstance(result, Rejected)
        return
    body = digits[:-1]
    total = sum(int(c) * (3 if i % 2 == 0 else 1) for i, c in enumerate(reversed(body)))
    right = (10 - total % 10) % 10 == int(digits[-1])
    assert isinstance(result, Barcode) is right
