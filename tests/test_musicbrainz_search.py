"""Finding a release by hand goes through the MusicBrainz adapter, and only it (TASKS R207).

``MusicBrainzClient.search_releases`` and ``releases_by_barcode``: the request
musicbrainzngs is asked to make, the answer read whatever its shape, the barcode
query built from digits only, and every call serialised by the adapter's lock so
two worker threads cannot share the process-wide socket timeout or pass the
library's rate limiter together.
"""

from __future__ import annotations

import threading
import time
from typing import Any
from unittest import mock

import musicbrainzngs
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from platterpus.adapters import musicbrainz_client
from platterpus.adapters.musicbrainz_client import (
    MAX_SEARCH_RESULTS,
    MusicBrainzClient,
    MusicBrainzNgsImpl,
    MusicBrainzQueryError,
    ReleaseDetail,
    ReleaseSummary,
    TocSignature,
)

_ANSWER: dict[str, Any] = {
    "release-count": 2,
    "release-list": [
        {
            "id": "r1",
            "title": "Album",
            "artist-credit": [{"name": "Artist", "artist": {"name": "Artist"}}],
            "date": "1999",
            "country": "GB",
            "barcode": "5012345678900",
            "medium-list": [{"format": "CD", "track-list": [], "track-count": 12}],
            "ext:score": "100",
        },
        {"title": "no id, so not offered"},
    ],
}


def _client() -> MusicBrainzNgsImpl:
    return MusicBrainzNgsImpl("platterpus-test", "0", "test@example.invalid")


def test_a_text_search_asks_for_the_fields_given_and_reads_the_answer() -> None:
    with mock.patch.object(
        musicbrainz_client.musicbrainzngs, "search_releases", return_value=_ANSWER
    ) as search:
        found = _client().search_releases(artist="Artist", title="", limit=10)
    search.assert_called_once_with(limit=10, artist="Artist")
    assert [s.mbid for s in found] == ["r1"]
    summary = found[0]
    assert (summary.title, summary.artist_credit, summary.track_count) == (
        "Album",
        "Artist",
        12,
    )
    assert summary.barcode == "5012345678900" and summary.medium_format == "CD"


def test_the_search_limit_is_held_to_its_range() -> None:
    with mock.patch.object(
        musicbrainz_client.musicbrainzngs, "search_releases", return_value={}
    ) as search:
        _client().search_releases(artist="a", title="b", limit=10_000)
        _client().search_releases(artist="a", title="b", limit=0)
    assert [c.kwargs["limit"] for c in search.call_args_list] == [
        MAX_SEARCH_RESULTS,
        1,
    ]


def test_a_barcode_search_sends_each_form_as_digits() -> None:
    with mock.patch.object(
        musicbrainz_client.musicbrainzngs, "search_releases", return_value=_ANSWER
    ) as search:
        _client().releases_by_barcode(("724384260927", "0724384260927"), limit=5)
    search.assert_called_once_with(
        query="barcode:724384260927 OR barcode:0724384260927", limit=5
    )


@pytest.mark.parametrize(
    "forms",
    [(), ("12345678 OR artist:x",), ("７２４３８４２６",), ("1234567",), ("1" * 15,)],
)
def test_a_barcode_that_is_not_digits_never_reaches_musicbrainz(
    forms: tuple[str, ...],
) -> None:
    with (
        mock.patch.object(musicbrainz_client.musicbrainzngs, "search_releases") as s,
        pytest.raises(MusicBrainzQueryError, match="refused"),
    ):
        _client().releases_by_barcode(forms, limit=5)
    s.assert_not_called()


def test_a_failed_search_is_the_documented_error() -> None:
    failure = musicbrainzngs.NetworkError("down")
    with (
        mock.patch.object(
            musicbrainz_client.musicbrainzngs, "search_releases", side_effect=failure
        ),
        pytest.raises(MusicBrainzQueryError, match="search failed"),
    ):
        _client().search_releases(artist="a", title="", limit=5)


def test_a_client_that_cannot_search_says_so_in_the_documented_error() -> None:
    class _Lookup(MusicBrainzClient):
        def releases_by_disc_id(self, disc_id: str) -> list[ReleaseSummary]:
            return []

        def releases_by_toc(self, toc: TocSignature) -> list[ReleaseSummary]:
            return []

        def release_by_mbid(
            self,
            mbid: str,
            *,
            disc_id: str = "",
            disc_track_count: int | None = None,
        ) -> ReleaseDetail:
            raise MusicBrainzQueryError("no")

        def set_user_agent(self, app: str, version: str, contact: str) -> None:
            return None

    with pytest.raises(MusicBrainzQueryError, match="not available"):
        _Lookup().search_releases(artist="a", title="", limit=1)
    with pytest.raises(MusicBrainzQueryError, match="not available"):
        _Lookup().releases_by_barcode(("12345670",), limit=1)


_JSON: st.SearchStrategy[Any] = st.recursive(
    st.none() | st.integers() | st.text(max_size=8) | st.sampled_from(["CD", "1"]),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(
            st.sampled_from(
                ["release-list", "id", "title", "medium-list", "track-count", "barcode"]
            )
            | st.text(max_size=4),
            inner,
            max_size=5,
        )
    ),
    max_leaves=20,
)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(payload=_JSON)
def test_a_search_answer_of_ANY_shape_is_a_list_or_the_documented_error(
    payload: object,
) -> None:
    with mock.patch.object(
        musicbrainz_client.musicbrainzngs, "search_releases", return_value=payload
    ):
        for search in (
            lambda: _client().search_releases(artist="a", title="b", limit=5),
            lambda: _client().releases_by_barcode(("12345670",), limit=5),
        ):
            try:
                found = search()
            except MusicBrainzQueryError:
                continue
            assert isinstance(found, list)
            assert all(isinstance(s, ReleaseSummary) and s.mbid for s in found)


def test_two_threads_never_hold_a_musicbrainz_call_at_once() -> None:
    """The lock: a second thread's call starts only after the first ends.

    Without it, one call restoring the process-wide socket timeout while the
    other opens its socket would leave that request with none.
    """
    inside = 0
    most = 0
    guard = threading.Lock()

    def slow(*_a: object, **_k: object) -> dict[str, Any]:
        nonlocal inside, most
        with guard:
            inside += 1
            most = max(most, inside)
        time.sleep(0.05)
        with guard:
            inside -= 1
        return {}

    with mock.patch.object(
        musicbrainz_client.musicbrainzngs, "search_releases", side_effect=slow
    ):
        threads = [
            threading.Thread(
                target=lambda: _client().search_releases(artist="a", title="", limit=1)
            )
            for _ in range(3)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)
    assert most == 1
