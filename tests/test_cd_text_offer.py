"""The disc's CD-TEXT as tags for the track list (``cd_text_offer.py``, TASKS R206)."""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st
from test_cyanrip_cd_text import INFO_WITH_CD_TEXT

from platterpus.adapters.musicbrainz_client import TrackSummary
from platterpus.cd_text_offer import (
    UNKNOWN_ALBUM,
    UNKNOWN_ARTIST,
    CdTextOffer,
    offer_from_cd_text,
)
from platterpus.parsers.cyanrip_cd_text import (
    CD_TEXT_NONE,
    CD_TEXT_PRESENT,
    CdText,
    CdTextFields,
    parse_cd_text,
)


def _present(disc: CdTextFields | None = None, **tracks: CdTextFields) -> CdText:
    """A `present` CdText; tracks given as ``t1=…``, ``t2=…``."""
    return CdText(
        state=CD_TEXT_PRESENT,
        disc=disc or CdTextFields(),
        tracks=tuple((int(name[1:]), block) for name, block in tracks.items()),
    )


def test_the_forks_fixture_offers_its_album_and_both_titles() -> None:
    offer = offer_from_cd_text(parse_cd_text(INFO_WITH_CD_TEXT), 2)
    assert offer == CdTextOffer(
        album_artist="Probe Disc Performer",
        album_title="Probe Disc Title",
        tracks=(
            TrackSummary(1, "Probe Track One", "Probe Artist One"),
            TrackSummary(2, "Probe Track Two", "Probe Artist Two"),
        ),
        titled=2,
        from_disc_album=True,
    )
    assert offer.summary() == (
        "This disc carries its own text (CD-TEXT): the album “Probe Disc "
        "Title” by Probe Disc Performer, with titles for 2 of 2 tracks."
    )


def test_a_missing_field_falls_back_to_the_unknown_rips_placeholder() -> None:
    offer = offer_from_cd_text(_present(t2=CdTextFields(title="Only Two")), 3)
    assert offer is not None
    assert offer.album_title == UNKNOWN_ALBUM
    assert offer.album_artist == UNKNOWN_ARTIST
    assert [t.title for t in offer.tracks] == ["Track 01", "Only Two", "Track 03"]
    assert {t.artist_credit for t in offer.tracks} == {UNKNOWN_ARTIST}
    assert offer.titled == 1
    assert "no album title, with titles for 1 of 3 tracks" in offer.summary()


def test_one_performer_on_every_naming_track_is_the_album_artist() -> None:
    same = CdTextFields(title="T", performer="Solo")
    offer = offer_from_cd_text(_present(t1=same, t2=same), 3)
    assert offer is not None
    assert offer.album_artist == "Solo"
    assert offer.tracks[2].artist_credit == "Solo"  # track 3 names none


def test_several_performers_leave_the_album_artist_unknown() -> None:
    offer = offer_from_cd_text(
        _present(
            t1=CdTextFields(title="A", performer="One"),
            t2=CdTextFields(title="B", performer="Two"),
        ),
        2,
    )
    assert offer is not None
    assert offer.album_artist == UNKNOWN_ARTIST
    assert [t.artist_credit for t in offer.tracks] == ["One", "Two"]


def test_a_track_beyond_the_discs_count_is_ignored() -> None:
    offer = offer_from_cd_text(
        _present(t1=CdTextFields(title="A"), t5=CdTextFields(title="E")), 2
    )
    assert offer is not None
    assert len(offer.tracks) == 2 and offer.titled == 1


def test_no_offer() -> None:
    """Each case that offers nothing, named; a loop, so the cases are not a
    computed parametrize that could shrink to none unseen."""
    title_only = _present(CdTextFields(title="T"))
    cases: dict[str, tuple[object, object]] = {
        "none": (CdText(state=CD_TEXT_NONE), 2),
        "not-present": (CdText(), 2),
        "nothing-a-placeholder-lacks": (
            _present(CdTextFields(message="only a message")),
            2,
        ),
        "no-tracks": (title_only, 0),
        "too-many-tracks": (title_only, 100),
        "a-bool": (title_only, True),
        "not-cd-text": ("not a CdText", 2),
    }
    offered = [name for name, args in cases.items() if offer_from_cd_text(*args)]
    assert offered == []
    assert offer_from_cd_text(title_only, 2) is not None  # the control


_FIELD = st.text(max_size=12)


@settings(max_examples=200, deadline=None)
@given(
    st.builds(CdTextFields, title=_FIELD, performer=_FIELD),
    st.lists(st.builds(CdTextFields, title=_FIELD, performer=_FIELD), max_size=5),
    st.integers(min_value=-2, max_value=120),
)
def test_offer_never_raises_and_has_a_row_per_track(
    disc: CdTextFields, tracks: list[CdTextFields], count: int
) -> None:
    cd_text = CdText(
        state=CD_TEXT_PRESENT,
        disc=disc,
        tracks=tuple(enumerate(tracks, start=1)),
    )
    offer = offer_from_cd_text(cd_text, count)
    if offer is not None:
        assert [t.number for t in offer.tracks] == list(range(1, count + 1))
        assert all(t.title and t.artist_credit for t in offer.tracks)
        assert offer.summary()


# --- Only some of the tracks' text was read (issue #738) --------------------------


def _one_of(tagged: int, **disc: str) -> CdText:
    """What a scan's one-track look gives: track 1's block, and the header's count."""
    return CdText(
        state=CD_TEXT_PRESENT,
        disc=CdTextFields(**disc),
        tracks=((1, CdTextFields(title="First", performer="A Guest")),),
        claimed_tracks_tagged=tagged,
    )


def test_an_offer_from_one_track_says_so_and_names_the_way_to_the_rest() -> None:
    """It said "with titles for 1 of 12 tracks", as if the disc had no more."""
    offer = offer_from_cd_text(_one_of(12, title="An Album"), 12)
    assert offer is not None and offer.more_unread
    said = offer.summary()
    assert "more tracks than were read (1 of 12)" in said and "Rescan disc" in said


def test_an_offer_made_while_the_rest_is_read_does_not_send_the_person_to_read_it() -> (
    None
):
    """*Rip as unknown album…* from the menu, with the other titles being read (R532)."""
    offer = offer_from_cd_text(_one_of(12, title="An Album"), 12, being_read=True)
    assert offer is not None and offer.more_unread and offer.being_read
    said = offer.summary()
    assert "1 of 12" in said and "being read now" in said and "Rescan" not in said
    whole = offer_from_cd_text(_one_of(1, title="An Album"), 1, being_read=True)
    assert whole is not None and not whole.being_read, "nothing is left to read"


def test_one_tracks_performer_is_not_the_albums() -> None:
    """The one track read may be the one with a guest."""
    offer = offer_from_cd_text(_one_of(12, title="An Album"), 12)
    assert offer is not None and offer.album_artist == UNKNOWN_ARTIST
    assert offer.tracks[0].artist_credit == "A Guest"
    named = offer_from_cd_text(_one_of(12, performer="The Band"), 12)
    assert named is not None and named.album_artist == "The Band"


def test_a_header_that_counts_wrongly_leaves_nothing_to_read() -> None:
    """Every track was asked, and the header still counts more than were given."""
    offer = offer_from_cd_text(_one_of(12, title="An Album"), 12, every_track_read=True)
    assert offer is not None and not offer.more_unread
    assert "with titles for 1 of 12 tracks" in offer.summary()
    assert offer.album_artist == "A Guest"
