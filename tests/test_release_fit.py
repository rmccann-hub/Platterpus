"""A release found by hand says, in words, how well it fits the disc (TASKS R207).

``submit_url_toc.py`` reads the disc's track lengths from the MusicBrainz URL
cyanrip prints; ``release_fit.py`` compares a candidate's track count and
lengths with them. Both never raise.
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.adapters.musicbrainz_client import ReleaseSummary, TrackSummary
from platterpus.release_fit import (
    CLOSE,
    DOES_NOT_FIT,
    FITS,
    NOT_CHECKED,
    ReleaseFit,
    fit_of,
)
from platterpus.submit_url_toc import DiscToc, toc_from_submit_url

#: A real submit URL from the fixtures: 13 tracks.
_URL = (
    "https://musicbrainz.org/cdtoc/attach?toc=1+13+228039+150+16414+33638+51378"
    "+69369+88891+104871+121645+138672+160748+178096+194680+212628&tracks=13"
    "&id=eyjySLXGdKigAjY3_C0nbBmNUHc-"
)


# --- The disc's lengths from its submit URL ------------------------------------


def test_the_toc_is_read_from_the_submit_url() -> None:
    toc = toc_from_submit_url(_URL)
    assert toc is not None
    assert (toc.first_track, toc.last_track, toc.lead_out) == (1, 13, 228039)
    assert toc.track_count == 13
    lengths = toc.track_lengths_ms()
    assert lengths[0] == round((16414 - 150) * 1000 / 75)  # 3:36.85
    assert lengths[-1] == round((228039 - 212628) * 1000 / 75)
    assert sum(lengths) == pytest.approx((228039 - 150) * 1000 / 75, abs=13)


@pytest.mark.parametrize(
    "url",
    [
        "",
        None,
        "https://musicbrainz.org/cdtoc/attach?id=abc-123",  # no toc
        "https://musicbrainz.org/cdtoc/attach?toc=1+16+260075&tracks=16",  # no offsets
        "https://x/?toc=1+2+300+150",  # two tracks, one offset
        "https://x/?toc=1+2+300+200+150",  # offsets out of order
        "https://x/?toc=1+1+100+150",  # lead-out before the track
        "https://x/?toc=0+1+300+150",  # track 0
        "https://x/?toc=1+1+9999999+150",  # past any CD
        "https://x/?toc=1+1+300+15a",
        "https://x/?toc=1+1+300+150&toc=1+1+300+150",  # two tocs
    ],
)
def test_a_toc_that_cannot_be_read_whole_is_none(url: object) -> None:
    assert toc_from_submit_url(url) is None


@settings(max_examples=300, deadline=None)
@given(
    url=st.one_of(
        st.text(max_size=200),
        st.builds(
            lambda xs: "https://x/?toc=" + "+".join(str(x) for x in xs),
            st.lists(st.integers(min_value=-5, max_value=500_000), max_size=12),
        ),
    )
)
def test_reading_the_toc_never_raises(url: str) -> None:
    toc = toc_from_submit_url(url)
    if toc is not None:
        assert len(toc.track_lengths_ms()) == toc.track_count
        assert all(length > 0 for length in toc.track_lengths_ms())


# --- The fit -------------------------------------------------------------------


def _summary(
    tracks: int | None = 3, discs: int = 1, undetermined: bool = False
) -> ReleaseSummary:
    return ReleaseSummary(
        mbid="m",
        title="T",
        artist_credit="A",
        track_count=tracks,
        total_discs=discs,
        medium_undetermined=undetermined,
    )


def _tracks(*lengths: int | None) -> tuple[TrackSummary, ...]:
    return tuple(
        TrackSummary(number=n, title=f"t{n}", length_ms=ms)
        for n, ms in enumerate(lengths, start=1)
    )


_DISC = (200_000, 180_000, 240_000)


def test_lengths_within_two_seconds_fit() -> None:
    fit = fit_of(_summary(), _tracks(201_000, 179_200, 240_000), _DISC, 3)
    assert fit.state == FITS and not fit.needs_warning
    assert fit.short.startswith("✓") and fit.words.startswith("✓")
    assert "3 tracks" in fit.words and "within 2 s" in fit.words


def test_a_track_a_few_seconds_off_is_close_and_warned() -> None:
    fit = fit_of(_summary(), _tracks(200_000, 185_000, 240_000), _DISC, 3)
    assert fit.state == CLOSE and fit.needs_warning
    assert fit.words.startswith("⚠")
    assert "track 2 is 0:05 longer on MusicBrainz (3:05, against 3:00" in fit.words


def test_a_track_far_off_does_not_fit() -> None:
    fit = fit_of(_summary(), _tracks(200_000, 180_000, 200_000), _DISC, 3)
    assert fit.state == DOES_NOT_FIT and fit.needs_warning
    assert "track 3 is 0:40 shorter" in fit.words


def test_another_track_count_does_not_fit_before_and_after_the_track_list() -> None:
    before = fit_of(_summary(tracks=4), None, _DISC, 3)
    assert before.state == DOES_NOT_FIT
    assert "the disc has 3 tracks, and this release has 4" in before.words
    after = fit_of(_summary(), _tracks(1, 2, 3, 4), _DISC, 3)
    assert after.state == DOES_NOT_FIT and "release's disc has 4" in after.words


def test_a_matching_count_before_the_track_list_is_not_checked_not_a_fit() -> None:
    fit = fit_of(_summary(), None, _DISC, 3)
    assert fit.state == NOT_CHECKED and not fit.needs_warning
    assert fit.short.startswith("ⓘ")
    assert "checked when" in fit.words


def test_a_multi_disc_set_waits_for_its_track_lists() -> None:
    fit = fit_of(_summary(tracks=12, discs=2), None, _DISC, 3)
    assert fit.state == NOT_CHECKED and "2-disc set" in fit.words


def test_no_lengths_on_musicbrainz_is_said_not_counted_as_a_fit() -> None:
    fit = fit_of(_summary(), _tracks(None, None, None), _DISC, 3)
    assert fit.state == NOT_CHECKED and "no track lengths" in fit.words


def test_some_lengths_missing_names_the_tracks() -> None:
    fit = fit_of(_summary(), _tracks(200_000, None, 240_500), _DISC, 3)
    assert fit.state == NOT_CHECKED
    assert "no length for track 2, so it was not compared" in fit.words


def test_a_disc_whose_toc_was_not_read_compares_counts_only() -> None:
    fit = fit_of(_summary(), _tracks(1, 2, 3), None, 3)
    assert fit.state == NOT_CHECKED and "were not read" in fit.words


def test_an_undetermined_disc_of_a_set_is_warned_even_when_lengths_fit() -> None:
    fit = fit_of(
        _summary(discs=2, undetermined=True),
        _tracks(200_000, 180_000, 240_000),
        _DISC,
        3,
    )
    assert fit.state == CLOSE and fit.needs_warning
    assert "2-disc set" in fit.words


@settings(max_examples=300, deadline=None)
@given(
    count=st.one_of(st.none(), st.integers(min_value=-2, max_value=120)),
    discs=st.integers(min_value=-1, max_value=9),
    lengths=st.one_of(
        st.none(), st.lists(st.one_of(st.none(), st.integers(-10, 10**7)), max_size=8)
    ),
    disc=st.one_of(st.none(), st.lists(st.integers(-10, 10**7), max_size=8)),
    scanned=st.integers(min_value=-1, max_value=99),
    undetermined=st.booleans(),
)
def test_the_fit_never_raises_and_always_has_a_mark(
    count: int | None,
    discs: int,
    lengths: list[int | None] | None,
    disc: list[int] | None,
    scanned: int,
    undetermined: bool,
) -> None:
    tracks = None if lengths is None else _tracks(*lengths)
    fit = fit_of(_summary(count, discs, undetermined), tracks, disc, scanned)
    assert isinstance(fit, ReleaseFit)
    assert fit.state in (FITS, CLOSE, DOES_NOT_FIT, NOT_CHECKED)
    assert fit.short[0] in "✓⚠ⓘ" and fit.words[0] == fit.short[0]


def test_disc_toc_lengths_are_positive_for_a_built_toc() -> None:
    toc = DiscToc(first_track=1, last_track=2, lead_out=1000, offsets=(150, 600))
    assert toc.track_lengths_ms() == (6000, 5333)
