"""Tests for platterpus.adapters.musicbrainz_client.

musicbrainzngs is monkeypatched so tests run offline. The shapes of the
fake responses match what real `musicbrainzngs.get_releases_by_discid`
and `get_release_by_id` return — verified against musicbrainzngs 0.7.1
docs and the upstream return-value shapes.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from typing import Any

import musicbrainzngs
import pytest

from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    MusicBrainzNgsImpl,
    MusicBrainzQueryError,
    ReleaseDetail,
    ReleaseSummary,
    TocSignature,
    TrackSummary,
)

# --- Sample MB response shapes --------------------------------------------


def _sample_disc_response() -> dict[str, Any]:
    """Shape returned by get_releases_by_discid for a successful lookup."""
    return {
        "disc": {
            "id": "abc-def-disc",
            "release-list": [
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "title": "The Dark Side of the Moon",
                    "artist-credit": [
                        {"artist": {"name": "Pink Floyd"}, "name": "Pink Floyd"},
                    ],
                    "date": "1973-03-01",
                    "country": "GB",
                    "disambiguation": "remastered",
                    "barcode": "5099902987682",
                    "medium-list": [
                        {
                            "format": "CD",
                            "track-count": "10",
                            "track-list": [],
                        }
                    ],
                    "label-info-list": [
                        {
                            "label": {"name": "Harvest"},
                            "catalog-number": "SHVL 804",
                        }
                    ],
                },
            ],
        }
    }


def _sample_release_by_id() -> dict[str, Any]:
    """Shape returned by get_release_by_id with recordings includes."""
    return {
        "release": {
            "id": "11111111-1111-1111-1111-111111111111",
            "title": "The Dark Side of the Moon",
            "artist-credit": [
                {"artist": {"name": "Pink Floyd"}, "name": "Pink Floyd"},
            ],
            "date": "1973-03-01",
            "country": "GB",
            # Folksonomy tags → genre is the highest-count one ("rock", 8).
            "tag-list": [
                {"name": "progressive rock", "count": "5"},
                {"name": "rock", "count": "8"},
            ],
            "medium-list": [
                {
                    "position": "1",
                    "format": "CD",
                    "track-count": "2",
                    "track-list": [
                        {
                            "position": "1",
                            "length": "67000",
                            "recording": {
                                "title": "Speak to Me",
                                "length": "67000",
                                # string-form isrc-list
                                "isrc-list": ["GBN9Y1100001"],
                                "artist-credit": [
                                    {
                                        "artist": {"name": "Pink Floyd"},
                                        "name": "Pink Floyd",
                                    },
                                ],
                            },
                        },
                        {
                            "position": "2",
                            "length": "165000",
                            "recording": {
                                "title": "Breathe",
                                "length": "165000",
                                # dict-form isrc-list
                                "isrc-list": [{"id": "GBN9Y1100002"}],
                                "artist-credit": [
                                    {
                                        "artist": {"name": "Pink Floyd"},
                                        "name": "Pink Floyd",
                                    },
                                ],
                            },
                        },
                    ],
                },
            ],
            "label-info-list": [],
        }
    }


# --- Fixtures --------------------------------------------------------------


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> MusicBrainzNgsImpl:
    """A constructed client with `set_useragent` stubbed out."""
    calls: list[tuple[str, str, str]] = []
    monkeypatch.setattr(
        musicbrainzngs,
        "set_useragent",
        lambda app, ver, ctx: calls.append((app, ver, ctx)),
    )
    impl = MusicBrainzNgsImpl(app="platterpus", version="0.0.1", contact="test@example")
    # Make the call list accessible to tests that care.
    impl._test_useragent_calls = calls  # type: ignore[attr-defined]
    return impl


# --- Construction ----------------------------------------------------------


def test_construction_sets_useragent(client: MusicBrainzNgsImpl) -> None:
    calls = client._test_useragent_calls  # type: ignore[attr-defined]
    assert calls == [("platterpus", "0.0.1", "test@example")]


def test_set_useragent_method_works_after_construction(
    client: MusicBrainzNgsImpl,
) -> None:
    client.set_user_agent("platterpus", "0.0.2", "other@example")
    calls = client._test_useragent_calls  # type: ignore[attr-defined]
    assert calls[-1] == ("platterpus", "0.0.2", "other@example")


# --- releases_by_disc_id ---------------------------------------------------


def test_releases_by_disc_id_parses_summary_fields(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        musicbrainzngs,
        "get_releases_by_discid",
        lambda *a, **kw: _sample_disc_response(),
    )

    results = client.releases_by_disc_id("abc-def-disc")

    assert len(results) == 1
    r = results[0]
    assert r.mbid == "11111111-1111-1111-1111-111111111111"
    assert r.title == "The Dark Side of the Moon"
    assert r.artist_credit == "Pink Floyd"
    assert r.date == "1973-03-01"
    assert r.country == "GB"
    assert r.track_count == 10
    assert r.medium_format == "CD"
    assert r.label == "Harvest"
    assert r.catalog_number == "SHVL 804"
    assert r.barcode == "5099902987682"
    assert r.disambiguation == "remastered"


def test_releases_by_disc_id_returns_empty_on_404(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB returning 404 means "no match" — not an error from the GUI's
    perspective. The picker just shows an empty candidate list."""

    class FakeCause:
        code = 404

    def boom(*a: Any, **kw: Any) -> Any:
        exc = musicbrainzngs.ResponseError("not found")
        exc.cause = FakeCause()  # type: ignore[attr-defined]
        raise exc

    monkeypatch.setattr(musicbrainzngs, "get_releases_by_discid", boom)

    assert client.releases_by_disc_id("no-match") == []


def test_releases_by_disc_id_raises_on_other_errors(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **kw: Any) -> Any:
        raise musicbrainzngs.WebServiceError("connection refused")

    monkeypatch.setattr(musicbrainzngs, "get_releases_by_discid", boom)

    with pytest.raises(MusicBrainzQueryError) as info:
        client.releases_by_disc_id("xxx")
    assert "connection refused" in str(info.value)


# --- releases_by_toc -------------------------------------------------------


def test_releases_by_toc_passes_toc_query_string(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: dict[str, Any] = {}

    def fake_call(disc_id: str, **kwargs: Any) -> Any:
        captured["disc_id"] = disc_id
        captured["kwargs"] = kwargs
        return _sample_disc_response()

    monkeypatch.setattr(musicbrainzngs, "get_releases_by_discid", fake_call)

    toc = TocSignature(
        first_track=1,
        last_track=2,
        lead_out_sector=33487,
        track_offsets=(150, 16414),
    )
    client.releases_by_toc(toc)

    assert captured["disc_id"] == "-"  # MB placeholder when only `toc` matters
    assert captured["kwargs"]["toc"] == "1 2 33487 150 16414"


# --- release_by_mbid -------------------------------------------------------


def test_release_by_mbid_returns_detail_with_tracks(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        musicbrainzngs,
        "get_release_by_id",
        lambda *a, **kw: _sample_release_by_id(),
    )

    detail = client.release_by_mbid("11111111-1111-1111-1111-111111111111")

    assert isinstance(detail, ReleaseDetail)
    assert detail.summary.title == "The Dark Side of the Moon"
    assert detail.summary.track_count == 2
    assert len(detail.tracks) == 2
    assert detail.tracks[0].number == 1
    assert detail.tracks[0].title == "Speak to Me"
    assert detail.tracks[0].length_ms == 67000
    assert detail.tracks[1].number == 2
    assert detail.tracks[1].title == "Breathe"
    # New silent-passthrough fields: genre (top tag), disc numbering, ISRCs
    # (both the string and dict isrc-list shapes are handled).
    assert detail.summary.genre == "rock"
    assert detail.summary.disc_number == 1
    assert detail.summary.total_discs == 1
    assert detail.tracks[0].isrc == "GBN9Y1100001"
    assert detail.tracks[1].isrc == "GBN9Y1100002"


def test_release_by_mbid_degrades_on_sparse_or_odd_metadata(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The genre/disc/ISRC extraction never raises and defaults cleanly when MB
    omits tags/ISRCs or returns odd shapes (a non-dict tag, an unnumbered
    medium, a blank ISRC before a real one)."""
    response = {
        "release": {
            "id": "x",
            "title": "T",
            "artist-credit": [],
            "tag-list": ["not-a-dict", {"name": "", "count": "9"}],  # both unusable
            "medium-list": [
                {
                    "track-list": [
                        {
                            "position": "1",
                            "recording": {
                                "title": "A",
                                "isrc-list": ["", {"id": "GBN9Y1100009"}],
                            },
                        },
                    ],
                },
            ],
        }
    }
    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", lambda *a, **kw: response)
    detail = client.release_by_mbid("x")
    assert detail.summary.genre == ""  # no usable tag → blank, not a crash
    assert detail.summary.disc_number == 1  # medium has no position
    assert detail.summary.total_discs == 1
    assert detail.tracks[0].isrc == "GBN9Y1100009"  # blank entry skipped


def test_release_by_mbid_raises_on_webservice_error(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **kw: Any) -> Any:
        raise musicbrainzngs.WebServiceError("server down")

    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", boom)

    with pytest.raises(MusicBrainzQueryError):
        client.release_by_mbid("any-mbid")


# --- TocSignature.to_query -------------------------------------------------


def test_toc_signature_renders_query_string() -> None:
    toc = TocSignature(
        first_track=1,
        last_track=3,
        lead_out_sector=50000,
        track_offsets=(150, 12345, 28900),
    )
    assert toc.to_query() == "1 3 50000 150 12345 28900"


# --- Artist credit rendering ----------------------------------------------


def test_artist_credit_handles_joining_strings(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB's artist-credit list interleaves artist dicts with joining
    strings (e.g., ' feat. '). The renderer must concatenate them."""

    response = {
        "disc": {
            "release-list": [
                {
                    "id": "x",
                    "title": "Single",
                    "artist-credit": [
                        {"artist": {"name": "Artist A"}, "name": "Artist A"},
                        " feat. ",
                        {"artist": {"name": "Artist B"}, "name": "Artist B"},
                    ],
                    "medium-list": [],
                    "label-info-list": [],
                }
            ]
        }
    }
    monkeypatch.setattr(
        musicbrainzngs, "get_releases_by_discid", lambda *a, **kw: response
    )

    summaries = client.releases_by_disc_id("x")
    assert summaries[0].artist_credit == "Artist A feat. Artist B"


# --- ABC discipline -------------------------------------------------------


def test_abstract_base_blocks_instantiation() -> None:
    with pytest.raises(TypeError):
        MusicBrainzClient()  # type: ignore[abstract]


# --- Dataclass invariants -------------------------------------------------


def test_release_summary_is_frozen() -> None:
    s = ReleaseSummary(mbid="x", title="t", artist_credit="a")
    with pytest.raises(FrozenInstanceError):
        s.title = "z"  # type: ignore[misc]


def test_track_summary_is_frozen() -> None:
    t = TrackSummary(number=1, title="x")
    with pytest.raises(FrozenInstanceError):
        t.title = "z"  # type: ignore[misc]


# --- multi-disc medium selection (the wiring, not the pure selector) --------
#
# `tests/test_medium_select.py` covers the selection RULES. These cover that
# `release_by_mbid` actually *calls* the selector with the disc context and
# hands the chosen medium onward — which the rule tests cannot see. Reverting
# the client to `medium-list[0]` leaves every rule test green and fails these,
# which is the whole reason they exist (the revert-prove check caught exactly
# that, for the fourth time in this project).


def _four_disc_release() -> dict:
    """A four-disc set where the disc in the drive is medium 2.

    Shaped after the real failure: medium 1 has 18 tracks, the disc has 16, and
    taking `medium-list[0]` sends cyanrip `-t 17=` and `-t 18=`.
    """

    def medium(position: int, count: int, disc_ids: list[str]) -> dict:
        return {
            "position": str(position),
            "format": "CD",
            "track-count": str(count),
            "disc-list": [{"id": d} for d in disc_ids],
            "track-list": [
                {
                    "position": str(n),
                    "recording": {"title": f"Disc {position} Track {n}"},
                }
                for n in range(1, count + 1)
            ],
        }

    return {
        "release": {
            "id": "rel",
            "title": "Boxed Set",
            "medium-list": [
                medium(1, 18, ["disc-one-id-"]),
                medium(2, 16, ["disc-two-id-"]),
                medium(3, 14, []),
                medium(4, 17, []),
            ],
        }
    }


def test_release_by_mbid_returns_the_medium_matching_the_disc_id(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The regression. Disc 2 is in the drive; its 16 titles must come back."""
    monkeypatch.setattr(
        musicbrainzngs, "get_release_by_id", lambda *a, **kw: _four_disc_release()
    )

    detail = client.release_by_mbid("rel", disc_id="disc-two-id-", disc_track_count=16)

    assert len(detail.tracks) == 16, "took the wrong medium's track list"
    assert detail.tracks[0].title == "Disc 2 Track 1"
    assert detail.summary.track_count == 16
    assert detail.summary.disc_number == 2
    assert detail.summary.total_discs == 4


def test_release_by_mbid_falls_back_to_the_track_count(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MB has no disc IDs for media 3 and 4; a unique count still resolves."""
    monkeypatch.setattr(
        musicbrainzngs, "get_release_by_id", lambda *a, **kw: _four_disc_release()
    )

    detail = client.release_by_mbid("rel", disc_track_count=14)

    assert len(detail.tracks) == 14
    assert detail.tracks[0].title == "Disc 3 Track 1"
    assert detail.summary.disc_number == 3


def test_release_by_mbid_requests_the_discids_include(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without `discids` MB omits every medium's `disc-list`, and the
    authoritative match silently degrades to the track-count guess. The
    behaviour above would still look right on a fixture that hard-codes
    disc-lists, so the include itself is asserted."""
    captured: dict = {}

    def fake(mbid: str, **kwargs: object) -> dict:
        captured.update(kwargs)
        return _four_disc_release()

    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", fake)
    client.release_by_mbid("rel", disc_id="disc-two-id-")

    assert "discids" in captured["includes"]


def test_release_by_mbid_with_no_disc_context_still_returns_a_release(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A caller with neither signal must still get a usable result — just an
    unconfident one. Degrading to an exception here would break the
    unknown-disc path, which has no disc ID to offer."""
    monkeypatch.setattr(
        musicbrainzngs, "get_release_by_id", lambda *a, **kw: _four_disc_release()
    )

    detail = client.release_by_mbid("rel")

    assert len(detail.tracks) == 18, "the documented fallback is the first medium"
    assert detail.summary.total_discs == 4


# --- Classical work and movement tags (TASKS R213) ---------------------------


def _classical_release(parents: int = 2, movements: int = 2) -> dict[str, Any]:
    """A one-disc release whose tracks are movements of ``parents`` works,
    in musicbrainzngs's shape (measured on a real release, 2026-12-16; see
    `tests/test_classical_tags.py`)."""
    tracks = []
    number = 0
    for parent in range(1, parents + 1):
        for movement in range(1, movements + 1):
            number += 1
            part_of = {
                "type": "parts",
                "direction": "backward",
                "ordering-key": str(movement),
                "work": {"id": f"parent-{parent}", "title": f"Work {parent}"},
            }
            work = {
                "id": f"w{number}",
                "title": f"Work {parent}: Movement {movement}",
                "work-relation-list": [part_of],
                "artist-relation-list": [
                    {"type": "composer", "artist": {"name": f"Composer {parent}"}}
                ],
            }
            tracks.append(
                {
                    "position": str(number),
                    "recording": {
                        "title": f"Track {number}",
                        "work-relation-list": [{"type": "performance", "work": work}],
                    },
                }
            )
    return {
        "release": {
            "id": "rel",
            "title": "Classical",
            "medium-list": [
                {"position": "1", "track-count": len(tracks), "track-list": tracks}
            ],
        }
    }


def _parts(count: int) -> dict[str, Any]:
    return {
        "work": {
            "work-relation-list": [
                {"type": "parts", "direction": "forward", "ordering-key": str(n)}
                for n in range(1, count + 1)
            ]
        }
    }


def test_release_by_mbid_reads_the_work_tags_and_asks_each_parent_once(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION (R213): the release fetch asked for no work relationships, so
    no track could carry WORK, MOVEMENT or COMPOSER. Each parent work is asked
    for its parts once, through the adapter, for MOVEMENTTOTAL."""
    captured: dict[str, Any] = {}
    asked: list[tuple[str, list[str]]] = []

    def release(mbid: str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return _classical_release()

    def work(work_id: str, includes: list[str]) -> dict[str, Any]:
        asked.append((work_id, includes))
        return _parts(4)

    monkeypatch.setattr(musicbrainzngs, "get_release_by_id", release)
    monkeypatch.setattr(musicbrainzngs, "get_work_by_id", work)

    detail = client.release_by_mbid("rel", disc_track_count=4)

    for include in (
        "recording-level-rels",
        "work-level-rels",
        "work-rels",
        "artist-rels",
    ):
        assert include in captured["includes"], include
    assert asked == [("parent-1", ["work-rels"]), ("parent-2", ["work-rels"])]
    third = detail.tracks[2].classical
    assert (third.work, third.movement_name, third.movement_number) == (
        "Work 2",
        "Movement 1",
        1,
    )
    assert third.movement_total == 4 and third.composer == "Composer 2"


def test_a_failed_parent_lookup_leaves_the_total_out_and_asks_no_more(
    client: MusicBrainzNgsImpl,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A stalled network must not cost one timeout per work: the first failure
    stops the lookups, and the release still loads with every other tag."""
    asked: list[str] = []

    def work(work_id: str, includes: list[str]) -> dict[str, Any]:
        asked.append(work_id)
        raise musicbrainzngs.NetworkError("offline")

    monkeypatch.setattr(
        musicbrainzngs, "get_release_by_id", lambda *a, **kw: _classical_release(3)
    )
    monkeypatch.setattr(musicbrainzngs, "get_work_by_id", work)

    with caplog.at_level("WARNING"):
        detail = client.release_by_mbid("rel", disc_track_count=6)

    assert asked == ["parent-1"]
    assert all(t.classical.movement_total is None for t in detail.tracks)
    assert detail.tracks[5].classical.movement_number == 2
    assert any("MOVEMENTTOTAL left out" in r.getMessage() for r in caplog.records)


def test_no_more_than_the_cap_of_parent_works_is_asked_for(
    client: MusicBrainzNgsImpl, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.adapters.musicbrainz_client import MAX_PARENT_LOOKUPS

    asked: list[str] = []

    def work(work_id: str, includes: list[str]) -> dict[str, Any]:
        asked.append(work_id)
        return _parts(1)

    many = MAX_PARENT_LOOKUPS + 3
    monkeypatch.setattr(
        musicbrainzngs,
        "get_release_by_id",
        lambda *a, **kw: _classical_release(many, movements=1),
    )
    monkeypatch.setattr(musicbrainzngs, "get_work_by_id", work)

    detail = client.release_by_mbid("rel", disc_track_count=many)

    assert len(asked) == MAX_PARENT_LOOKUPS
    totals = [t.classical.movement_total for t in detail.tracks]
    assert totals == [1] * MAX_PARENT_LOOKUPS + [None] * 3
