"""The disc's MCN ranks the release picker's candidates (``release_ranking.py``, R208)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.disc_mcn import DiscMcn, read_value
from platterpus.release_ranking import McnRanking, as_ean13, rank_by_mcn

_MCN = read_value("0724384260927")  # 13 digits, as `Disc MCN:` prints one


def _release(mbid: str, barcode: str = "") -> ReleaseSummary:
    return ReleaseSummary(mbid=mbid, title="T", artist_credit="A", barcode=barcode)


def _order(ranking: McnRanking) -> list[str]:
    return [r.mbid for r in ranking.releases]


@pytest.mark.parametrize(
    ("barcode", "expected"),
    [
        ("0724384260927", "0724384260927"),
        ("724384260927", "0724384260927"),  # UPC-A
        ("00724384260927", "0724384260927"),  # GTIN-14, indicator 0
        ("0 724384 260927", "0724384260927"),  # grouped
        ("0-724384-260927", "0724384260927"),
        ("12345678", None),  # EAN-8: not an MCN's shape
        ("10724384260927", None),  # GTIN-14 with another indicator
        ("", None),
        ("none", None),
        ("０７２４３８４２６０９２７", None),  # full-width digits
        (None, None),
    ],
)
def test_as_ean13(barcode: object, expected: str | None) -> None:
    assert as_ean13(barcode) == expected


def test_a_matching_barcode_goes_first_and_the_reason_says_so() -> None:
    releases = [
        _release("a", "5099902987620"),
        _release("b", "724384260927"),
        _release("c"),
    ]
    ranking = rank_by_mcn(releases, _MCN)
    assert _order(ranking) == ["b", "a", "c"]
    assert ranking.matched == 1
    assert ranking.is_match(0) and not ranking.is_match(1)
    assert "The first release's barcode matches" in ranking.reason
    assert "0724384260927" in ranking.reason
    assert "check the release before you pick it" in ranking.reason


def test_several_matches_keep_musicbrainzs_order_within_each_group() -> None:
    releases = [
        _release("a"),
        _release("b", "0724384260927"),
        _release("c"),
        _release("d", "724384260927"),
    ]
    ranking = rank_by_mcn(releases, _MCN)
    assert _order(ranking) == ["b", "d", "a", "c"]
    assert ranking.matched == 2
    assert "The first 2 releases' barcodes match" in ranking.reason


def test_no_match_keeps_the_order_and_says_so() -> None:
    releases = [_release("a", "5099902987620"), _release("b")]
    ranking = rank_by_mcn(releases, _MCN)
    assert _order(ranking) == ["a", "b"]
    assert ranking.matched == 0
    assert ranking.reason.startswith("No release's barcode matches")


def test_every_release_matching_does_not_tell_them_apart() -> None:
    releases = [_release("a", "0724384260927"), _release("b", "724384260927")]
    ranking = rank_by_mcn(releases, _MCN)
    assert _order(ranking) == ["a", "b"]
    assert "does not tell them apart" in ranking.reason


def test_an_mcn_not_read_leaves_the_order_and_says_nothing() -> None:
    """Every MCN state but `read`; a loop, so the cases cannot shrink unseen."""
    not_read: list[object] = [
        DiscMcn(),  # no line
        read_value("0000000000000"),  # upstream's all-zero code
        read_value("none (libcdio returned none)"),
        read_value("unknown (the driver does not report reading MCN)"),
        read_value("12345"),  # unrecognised
        "0724384260927",  # not a DiscMcn
    ]
    releases = [_release("a"), _release("b", "0000000000000")]
    for mcn in not_read:
        ranking = rank_by_mcn(releases, mcn)
        assert _order(ranking) == ["a", "b"], mcn
        assert ranking.matched == 0 and ranking.reason == "", mcn


@settings(max_examples=200, deadline=None)
@given(
    st.lists(st.text(max_size=16), max_size=6),
    st.one_of(st.none(), st.text(max_size=16)),
)
def test_ranking_never_raises_and_only_reorders(
    barcodes: list[str], mcn_text: str | None
) -> None:
    releases = [_release(str(i), b) for i, b in enumerate(barcodes)]
    mcn = read_value(mcn_text) if mcn_text is not None else None
    ranking = rank_by_mcn(releases, mcn)
    assert sorted(_order(ranking)) == sorted(r.mbid for r in releases)
    assert 0 <= ranking.matched <= len(releases)
