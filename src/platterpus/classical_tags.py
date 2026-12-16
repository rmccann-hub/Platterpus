# SPDX-License-Identifier: GPL-3.0-only
"""Classical work and movement tags, read from MusicBrainz's work relationships.

**Why this exists** (TASKS R213; the parity audit of 2026-11-25, `docs/eac-parity.md`
Part H.6 item 24, dBpoweramp has it; the owner's *"One release, everything"* of
2026-12-16). A symphony on a CD is four tracks, and a library that knows only
their titles cannot say they are one work in four movements. MusicBrainz knows:
each recording *performs* a work, and a movement's work is a numbered *part of*
its symphony's. This module turns those relationships into the tags Picard uses
for classical music, so a player that groups by work can.

**The tag names are Picard's.** In a FLAC (Vorbis comments) Picard writes the work
as ``WORK``, the movement's name as ``MOVEMENTNAME``, its number as ``MOVEMENT``
and the count of movements as ``MOVEMENTTOTAL``, and the composers as
``COMPOSER``: read in Picard's own source, ``metabrainz/picard@75e0bc27``
``picard/formats/vorbis.py:150-152`` (its ``movement`` and ``movementnumber``
are swapped on the way to the file; every other name is upper-cased) and the
tag list ``picard/const/tags.py`` (``movement``, ``movementnumber``,
``movementtotal``, ``work``, ``composer``); the same table is Picard's
documentation, *Appendix: Picard tag mapping*
(https://picard-docs.musicbrainz.org/en/appendices/tag_mapping.html). We hand
cyanrip the lower-case keys and cyanrip upper-cases every key on its way to the
file (``crip_output_tags``, ``cyanrip@582d50a2:src/utils.h:71-80``); FFmpeg's
FLAC writer keeps all five names as they are (measured with FFmpeg 6.1.1,
2026-12-16).

**Only what MusicBrainz says, never a guess.** Picard itself fills ``work`` and
``composer`` from MusicBrainz and leaves the movement tags to the user or a
plugin (``picard/const/tags.py``: ``is_from_mb=False``). We fill the movement
tags too, but only from the relationship that states them:

* ``WORK`` and ``COMPOSER`` need the recording's *performance* relationship to a
  work (and the work's *composer* relationships). No relationship, no tags.
* The movement tags need more: the performed work is a *part of* exactly one
  other work, and that relationship carries the part's position (MusicBrainz's
  ``ordering-key``). Then ``WORK`` is the parent's title, ``MOVEMENT`` is the
  position and ``MOVEMENTNAME`` is the part's own title. Two parents, or none,
  or no position, and the movement tags are left out; ``WORK`` is then the
  performed work's own title, as Picard writes it.
* ``MOVEMENTTOTAL`` needs the parent's own list of parts, which the release
  lookup does not carry; the adapter asks MusicBrainz for each parent work once
  (:func:`movement_total_from_work`). A lookup that fails leaves it out.

**The movement's name.** MusicBrainz writes a part's title as its parent's, a
colon and the part's own (*Style / Classical / Track Title*,
https://musicbrainz.org/doc/Style/Classical/Track/Title, and the English
classical guidelines' *"Five Flower Songs, op. 47: No. 1. To Daffodils"*), and
movements of a numbered work start with their Roman numeral (measured on the
release ``e1bb14ae-cb3d-4582-b4be-7ed1f558a0cb``, 2026-12-16: *"Symphony no. 5
in C minor, op. 67: I. Allegro con brio"*). ``MOVEMENTNAME`` drops the parent's
title and colon only when the title starts with exactly them, and the numeral
only when it is exactly this movement's number: a player shows ``MOVEMENT`` as
"I." itself, so keeping it would read "I. I. Allegro con brio". Anything else is
kept as MusicBrainz wrote it.

Pure: no Qt, no I/O. The parsers read MusicBrainz's answer as musicbrainzngs
0.7.1 parses it, which is external input, so they **never raise**: a malformed
answer gives empty tags.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Final

#: How several composers or several works are joined in one value: Picard's own
#: separator for a multi-valued tag shown as text (``"; "``). One value per key
#: is what cyanrip's ``-t`` can carry.
JOIN: Final[str] = "; "

#: A movement number past this is not a movement number (and keeps the Roman
#: numeral table below finite). The longest numbered works run to a few hundred
#: parts; 999 leaves room without accepting nonsense.
MAX_MOVEMENT: Final[int] = 999

_ROMAN: Final[tuple[tuple[int, str], ...]] = (
    (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"),
    (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
)  # fmt: skip


@dataclass(frozen=True)
class ClassicalTags:
    """One track's work and movement tags, as MusicBrainz states them.

    Every field empty (``""`` or ``None``) means MusicBrainz stated nothing.
    ``parent_work_id`` is not a tag: it is the work whose parts the adapter
    counts for ``movement_total``.
    """

    work: str = ""
    movement_name: str = ""
    movement_number: int | None = None
    movement_total: int | None = None
    composer: str = ""
    parent_work_id: str = ""

    def tag_pairs(self) -> tuple[tuple[str, str], ...]:
        """``(cyanrip key, value)`` for each tag this track carries, in order.

        The keys are lower case, as cyanrip's other keys are; cyanrip
        upper-cases them into the file's ``WORK``, ``MOVEMENTNAME``,
        ``MOVEMENT``, ``MOVEMENTTOTAL`` and ``COMPOSER``.
        """
        pairs: list[tuple[str, str]] = []
        if self.work:
            pairs.append(("work", self.work))
        if self.movement_name:
            pairs.append(("movementname", self.movement_name))
        if self.movement_number is not None:
            pairs.append(("movement", str(self.movement_number)))
        if self.movement_total is not None:
            pairs.append(("movementtotal", str(self.movement_total)))
        if self.composer:
            pairs.append(("composer", self.composer))
        return tuple(pairs)

    def with_total(self, total: int | None) -> ClassicalTags:
        """These tags with ``movement_total`` set, when ``total`` can be right.

        A count smaller than this movement's own number contradicts it, so it
        is not written (it would be a wrong tag, not a missing one).
        """
        if (
            total is None
            or self.movement_number is None
            or total < self.movement_number
            or total > MAX_MOVEMENT
        ):
            return self
        return replace(self, movement_total=total)


def roman(number: int) -> str:
    """``number`` (1 to :data:`MAX_MOVEMENT`) in upper-case Roman numerals."""
    out: list[str] = []
    for value, letters in _ROMAN:
        while number >= value:
            out.append(letters)
            number -= value
    return "".join(out)


def _text(value: object) -> str:
    """A string field of the answer, stripped; anything else is ``""``."""
    return value.strip() if isinstance(value, str) else ""


def _dicts(value: object) -> list[Mapping[str, object]]:
    """The dictionaries in a list field of the answer; anything else is none."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, Mapping)]


def _position(value: object) -> int | None:
    """A part's ``ordering-key`` as a movement number, or None.

    Only plain ASCII digits make a number: the field is external text.
    """
    text = _text(value)
    if not text or not text.isascii() or not text.isdigit():
        return None
    number = int(text)
    return number if 1 <= number <= MAX_MOVEMENT else None


def movement_name(part_title: str, parent_title: str, number: int) -> str:
    """The movement's own name, out of its MusicBrainz title. Pure.

    Drops ``"<parent title>: "`` when the title starts with exactly that, then
    ``"<number in Roman numerals>. "`` when what is left starts with exactly
    that, each only when something is left after it.
    """
    name = part_title
    prefix = f"{parent_title}: "
    if parent_title and name.startswith(prefix) and len(name) > len(prefix):
        name = name[len(prefix) :]
    numeral = f"{roman(number)}. "
    if name.startswith(numeral) and len(name) > len(numeral):
        name = name[len(numeral) :]
    return name or part_title


def _composers(work: Mapping[str, object]) -> list[str]:
    """The names of a work's composers, in MusicBrainz's order, each once."""
    names: list[str] = []
    for relation in _dicts(work.get("artist-relation-list")):
        if _text(relation.get("type")) != "composer":
            continue
        artist = relation.get("artist")
        name = _text(artist.get("name")) if isinstance(artist, Mapping) else ""
        if name and name not in names:
            names.append(name)
    return names


def _parents(
    work: Mapping[str, object],
) -> list[tuple[Mapping[str, object], int | None]]:
    """The works this one is a numbered *part of*: ``(parent, position)`` each.

    A ``parts`` relationship read from the part's side has ``direction``
    ``backward``; other relationships that carry an ``ordering-key`` (a medley,
    say) are not parts and are not read.
    """
    found: list[tuple[Mapping[str, object], int | None]] = []
    for relation in _dicts(work.get("work-relation-list")):
        if _text(relation.get("type")) != "parts":
            continue
        if _text(relation.get("direction")) != "backward":
            continue
        parent = relation.get("work")
        if isinstance(parent, Mapping) and _text(parent.get("title")):
            found.append((parent, _position(relation.get("ordering-key"))))
    return found


def from_recording(recording: object) -> ClassicalTags:
    """One recording's classical tags, from its work relationships. Never raises.

    ``recording`` is one ``recording`` of a musicbrainzngs release answer
    fetched with ``recording-level-rels``, ``work-rels``, ``work-level-rels``
    and ``artist-rels``.
    """
    if not isinstance(recording, Mapping):
        return ClassicalTags()
    works: list[Mapping[str, object]] = []
    for relation in _dicts(recording.get("work-relation-list")):
        if _text(relation.get("type")) != "performance":
            continue
        work = relation.get("work")
        if isinstance(work, Mapping) and _text(work.get("title")):
            works.append(work)
    if not works:
        return ClassicalTags()
    composers: list[str] = []
    for work in works:
        composers += [name for name in _composers(work) if name not in composers]
    composer = JOIN.join(composers)
    if len(works) > 1:
        # A medley performs several works: each is named, none is a movement.
        titles: list[str] = []
        for work in works:
            if _text(work.get("title")) not in titles:
                titles.append(_text(work.get("title")))
        return ClassicalTags(work=JOIN.join(titles), composer=composer)
    work = works[0]
    title = _text(work.get("title"))
    parents = _parents(work)
    if len(parents) != 1:
        return ClassicalTags(work=title, composer=composer)
    parent, number = parents[0]
    if number is None:
        return ClassicalTags(work=title, composer=composer)
    parent_title = _text(parent.get("title"))
    return ClassicalTags(
        work=parent_title,
        movement_name=movement_name(title, parent_title, number),
        movement_number=number,
        composer=composer,
        parent_work_id=_text(parent.get("id")),
    )


def movement_total_from_work(response: object) -> int | None:
    """How many numbered parts a work has, from a musicbrainzngs work answer.

    ``response`` is ``get_work_by_id(id, includes=["work-rels"])``. The parts
    are its ``parts`` relationships read from the parent's side (``direction``
    ``forward``) that carry a position; a work with none gives None, never 0.
    Never raises.
    """
    work = response.get("work") if isinstance(response, Mapping) else None
    if not isinstance(work, Mapping):
        return None
    positions: set[int] = set()
    for relation in _dicts(work.get("work-relation-list")):
        if _text(relation.get("type")) != "parts":
            continue
        if _text(relation.get("direction")) != "forward":
            continue
        position = _position(relation.get("ordering-key"))
        if position is not None:
            positions.add(position)
    return len(positions) or None
