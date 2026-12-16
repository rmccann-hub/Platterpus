# SPDX-License-Identifier: GPL-3.0-only
"""Classical work and movement tags from MusicBrainz's work relationships (TASKS R213).

The answers below have the shape musicbrainzngs 0.7.1 gives a release fetched
with ``recording-level-rels``, ``work-level-rels``, ``work-rels`` and
``artist-rels``: measured on 2026-12-16 against the release
``e1bb14ae-cb3d-4582-b4be-7ed1f558a0cb`` (Beethoven's Fifth and Seventh), cut to
the fields the parser reads plus the neighbours it must not mistake for them
(an arrangement, a medley that carries its own ordering key). MusicBrainz's core
data is public domain (CC0).
"""

from __future__ import annotations

from typing import Any, Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import classical_tags
from platterpus.classical_tags import ClassicalTags

_FIFTH = "Symphony no. 5 in C minor, op. 67"


def _work(
    title: str, *relations: dict[str, Any], composers: tuple[str, ...] = ()
) -> dict[str, Any]:
    work: dict[str, Any] = {"id": f"id-{title}", "title": title}
    if relations:
        work["work-relation-list"] = list(relations)
    if composers:
        work["artist-relation-list"] = [
            {"type": "composer", "direction": "backward", "artist": {"name": name}}
            for name in composers
        ] + [
            {"type": "lyricist", "direction": "backward", "artist": {"name": "Not Me"}}
        ]
    return work


def _part_of(parent: str, position: str | None, kind: str = "parts") -> dict[str, Any]:
    relation: dict[str, Any] = {
        "type": kind,
        "direction": "backward",
        "work": {"id": f"id-{parent}", "title": parent, "type": "Symphony"},
    }
    if position is not None:
        relation["ordering-key"] = position
    return relation


def _recording(*works: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": "rec",
        "title": "x",
        "work-relation-list": [
            {"type": "performance", "direction": "forward", "work": work}
            for work in works
        ],
    }


def test_a_movement_gets_its_work_name_number_and_composer() -> None:
    """REGRESSION (R213): a symphony's movements carried no work tags at all."""
    movement = _work(
        f"{_FIFTH}: I. Allegro con brio",
        {"type": "arrangement", "direction": "forward", "work": {"title": "Arr"}},
        _part_of("Quodlibet for Small Orchestra: Adagio", "13", kind="medley"),
        _part_of(_FIFTH, "1"),
        composers=("Ludwig van Beethoven",),
    )
    tags = classical_tags.from_recording(_recording(movement))
    assert tags == ClassicalTags(
        work=_FIFTH,
        movement_name="Allegro con brio",
        movement_number=1,
        composer="Ludwig van Beethoven",
        parent_work_id=f"id-{_FIFTH}",
    )
    assert tags.tag_pairs() == (
        ("work", _FIFTH),
        ("movementname", "Allegro con brio"),
        ("movement", "1"),
        ("composer", "Ludwig van Beethoven"),
    )


def test_the_total_comes_from_the_parents_own_parts_and_is_never_contradicted() -> None:
    parent = {
        "work": {
            "id": "p",
            "title": _FIFTH,
            "work-relation-list": [
                {"type": "parts", "direction": "forward", "ordering-key": str(n),
                 "work": {"title": f"{_FIFTH}: {n}"}}
                for n in range(1, 5)
            ] + [
                # Not parts of this work: read from the other side, or another type.
                {"type": "parts", "direction": "backward", "ordering-key": "9",
                 "work": {"title": "A collection"}},
                {"type": "medley", "direction": "backward", "ordering-key": "7",
                 "work": {"title": "Quodlibet"}},
            ],
        }
    }  # fmt: skip
    assert classical_tags.movement_total_from_work(parent) == 4
    movement = classical_tags.from_recording(
        _recording(_work(f"{_FIFTH}: II. Andante", _part_of(_FIFTH, "2")))
    )
    assert movement.with_total(4).movement_total == 4
    assert ("movementtotal", "4") in movement.with_total(4).tag_pairs()
    # A count below this movement's own number contradicts it: left out.
    assert movement.with_total(1).movement_total is None
    assert movement.with_total(None) is movement
    assert classical_tags.movement_total_from_work({"work": {"title": "x"}}) is None


#: Each case MusicBrainz's answer can take and what it gives: built with an
#: expression per case, so `test_the_unstated_cases_table_is_complete` counts it.
_UNSTATED: Final[tuple[tuple[dict[str, Any], ClassicalTags], ...]] = (
    # No performance relationship: nothing is stated, nothing is written.
    ({"title": "x"}, ClassicalTags()),
    (_recording(), ClassicalTags()),
    # A work that is part of nothing: its own title is the work, as Picard writes.
    (_recording(_work("Yesterday", composers=("A", "B", "A"))),
     ClassicalTags(work="Yesterday", composer="A; B")),
    # A part with no position: the work is named, no movement is guessed.
    (_recording(_work(f"{_FIFTH}: I. X", _part_of(_FIFTH, None))),
     ClassicalTags(work=f"{_FIFTH}: I. X")),
    # Part of two works: which one is the movement's is not stated.
    (_recording(_work("Part", _part_of("One", "1"), _part_of("Two", "3"))),
     ClassicalTags(work="Part")),
    # A position that is not a number is no position.
    (_recording(_work("Part", _part_of("One", "1a"))), ClassicalTags(work="Part")),
    # A medley performs two works: both named, no movement.
    (_recording(_work("First", _part_of("P", "1")), _work("Second")),
     ClassicalTags(work="First; Second")),
)  # fmt: skip


def test_the_unstated_cases_table_is_complete() -> None:
    """The floor under the sweep below: an emptied table would pass it."""
    assert len(_UNSTATED) >= 7


@pytest.mark.parametrize(("recording", "expected"), _UNSTATED)
def test_only_what_musicbrainz_states_is_written(
    recording: dict[str, Any], expected: ClassicalTags
) -> None:
    assert classical_tags.from_recording(recording) == expected


@pytest.mark.parametrize(
    ("title", "parent", "number", "name"),
    [
        (f"{_FIFTH}: III. Scherzo. Allegro", _FIFTH, 3, "Scherzo. Allegro"),
        # The numeral is dropped only when it is this movement's number.
        (f"{_FIFTH}: II. Andante", _FIFTH, 3, "II. Andante"),
        # A part titled without its parent's title keeps its whole title.
        ("Andante con moto", _FIFTH, 2, "Andante con moto"),
        ("IV. Allegro", _FIFTH, 4, "Allegro"),
        # Nothing would be left: the whole title stays.
        (f"{_FIFTH}: ", _FIFTH, 1, f"{_FIFTH}: "),
        ("I. ", _FIFTH, 1, "I. "),
        ("Op. 47: No. 1. To Daffodils", "Op. 47", 1, "No. 1. To Daffodils"),
    ],
)
def test_the_movement_name_drops_only_the_parent_and_its_own_numeral(
    title: str, parent: str, number: int, name: str
) -> None:
    assert classical_tags.movement_name(title, parent, number) == name


def test_roman_numerals() -> None:
    assert [classical_tags.roman(n) for n in (1, 4, 9, 14, 40, 90, 400, 999)] == [
        "I", "IV", "IX", "XIV", "XL", "XC", "CD", "CMXCIX",
    ]  # fmt: skip


_answers = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=12),
    lambda inner: st.lists(inner, max_size=4)
    | st.dictionaries(
        st.sampled_from(
            ["work-relation-list", "artist-relation-list", "type", "direction",
             "ordering-key", "work", "title", "artist", "name", "id"]
        ) | st.text(max_size=6),
        inner,
        max_size=6,
    ),
    max_leaves=25,
)  # fmt: skip


@settings(max_examples=300, deadline=None)
@given(_answers)
def test_the_parsers_never_raise(answer: object) -> None:
    """MusicBrainz's answer is external input: anything gives tags, never an error."""
    tags = classical_tags.from_recording(answer)
    assert isinstance(tags, ClassicalTags)
    assert all(isinstance(v, str) for _k, v in tags.tag_pairs())
    total = classical_tags.movement_total_from_work(answer)
    assert total is None or total >= 1
    nested = classical_tags.movement_total_from_work({"work": answer})
    assert nested is None or nested >= 1
