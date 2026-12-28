# SPDX-License-Identifier: GPL-3.0-only
"""The disc's own words: cyanrip's ``CD-TEXT:`` lines, read into a :class:`CdText`.

**Why (TASKS R206, parity with EAC, abcde, dBpoweramp, EZ CD, fre:ac, foobar2000
and K3b).** A disc MusicBrainz does not know got placeholder tags even when it
carries its album, artist and titles as CD-TEXT, which cyanrip prints on the
``-I`` run we make for every disc. Read here, it is offered as tags
(``cd_text_offer.py``), never applied unasked, and only once MusicBrainz, asked
first through ``MusicBrainzClient``, has no release (Critical rule 5).

**What cyanrip prints** (the fork's provider contract, section P2b, as filed in
``docs/handshake/inbound/artifacts/round-43-lap-05-provider-contract-g93422c9.md``;
the code at ``cyanrip@ce0be45:src/cyanrip_log.c:53-88`` and ``:1241-1244``):

* in the start report, at column 0, one header line in one of two forms::

      CD-TEXT:        none reported by libcdio (absent, or unreadable by this driver)
      CD-TEXT:        present (English, 5 disc fields, 2 of 2 tracks tagged)

  and, under ``present``, the disc's fields, each ``    <key>: <value>`` (four
  spaces), the values aligned one space past the longest key's colon;
* in each track's block (``Track 1 info:`` on ``-I``, ``cyanrip@ce0be45:
  src/cyanrip_main.c:5420``; a rip's ``Track 1 read …`` in a log), after its
  ``Metadata:`` block, a heading ``  CD-TEXT:`` (two spaces) and that track's
  fields the same way. A track with none has no heading.

The keys are libcdio's table (``cdtext.h``), in its order (:data:`KEYS`); a
field the disc does not carry, or carries empty, is not printed.
**What is stable and what is not.** The header in both forms, the keys, the
indentation and the order are stable (the contract's word); each VALUE is the
disc's own text, escaped by cyanrip so a control character or a byte that is not
UTF-8 shows as ``<U+XXXX>`` or ``<0xHH>``. We screen each value again
(``inbound_text``): one that still carries a control character or a replacement
character is not kept, and a warning names it, because a tag that is not the
disc's text is worse than no tag.

**The states** (:attr:`CdText.state`), tri-state at heart:

* ``present``: the header said so; :attr:`CdText.disc` and :attr:`CdText.tracks`
  hold what was printed;
* ``none``: libcdio returned nothing. Not "the disc has none": libcdio answers the
  same for a disc without CD-TEXT and for a driver that cannot read it, so the
  fork's wording says both, and so do we;
* ``unrecognised``: a header in a shape this build does not know, or printed more
  than once (an echoed value with a line break can forge one, the ``Disc MCN:``
  reader's guard in ``cyanrip_info.py``). Nothing is kept; a warning says why;
* ``not_present``: no header line (an older build, or a report cut short).

Pure, Qt-free, never raises, linear in time: ``tests/test_cyanrip_cd_text.py``.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, fields
from typing import Final

from platterpus import inbound_text

log = logging.getLogger(__name__)

#: The header said ``present``.
CD_TEXT_PRESENT: Final[str] = "present"
#: The header said libcdio reported none (absent, or unreadable by the driver).
CD_TEXT_NONE: Final[str] = "none"
#: A header in a shape we do not know, or more than one: nothing is kept.
CD_TEXT_UNRECOGNISED: Final[str] = "unrecognised"
#: No header line at all.
CD_TEXT_NOT_PRESENT: Final[str] = "not_present"

#: The longest value kept. CD-TEXT's packs make a few hundred characters per
#: field the practical ceiling; a longer "value" is not a disc's text.
MAX_VALUE_CHARS: Final[int] = 512


@dataclass(frozen=True)
class CdTextFields:
    """One block of CD-TEXT (the disc's, or one track's): libcdio's ten fields.

    Named as cyanrip prints them (``cdtext.h``); "" where the disc carries none.
    """

    title: str = ""
    performer: str = ""
    songwriter: str = ""
    composer: str = ""
    message: str = ""
    arranger: str = ""
    isrc: str = ""
    upc_ean: str = ""
    genre: str = ""
    discid: str = ""

    def is_empty(self) -> bool:
        """True when the block carries no field at all."""
        return not any(getattr(self, key) for key in KEYS)


#: Every key cyanrip prints, in libcdio's order: the dataclass's own field names,
#: so the two cannot drift apart.
KEYS: Final[tuple[str, ...]] = tuple(f.name for f in fields(CdTextFields))


@dataclass(frozen=True)
class CdText:
    """What a report's ``CD-TEXT:`` lines said; see the module docstring.

    ``tracks`` pairs a track number with its block, in the order printed, only
    for tracks that printed one. ``claimed_tracks_tagged`` is the header's own
    count (``2 of 2 tracks tagged``), None when it gave none, kept so a reader can
    see a report that printed fewer blocks than it counted (an ``-l`` run).
    """

    state: str = CD_TEXT_NOT_PRESENT
    language: str = ""
    disc: CdTextFields = field(default_factory=CdTextFields)
    tracks: tuple[tuple[int, CdTextFields], ...] = ()
    claimed_tracks_tagged: int | None = None

    def track(self, number: int) -> CdTextFields:
        """Track ``number``'s block, or an empty one when it printed none."""
        for track_number, block in self.tracks:
            if track_number == number:
                return block
        return CdTextFields()


# The header, at column 0. The value is everything after the label's padding.
_HEADER: Final[re.Pattern[str]] = re.compile(r"^CD-TEXT:[ \t]+(?P<value>\S[^\n]*)$")
# Its two forms. The language is whatever libcdio names it ("unknown language"
# for a .toc or a CUE sheet's inline text); no parenthesis, since the form uses them.
_PRESENT: Final[re.Pattern[str]] = re.compile(
    r"^present \((?P<language>[^()\n]{1,80}), (?P<disc>\d{1,3}) disc fields?, "
    r"(?P<tagged>\d{1,3}) of (?P<total>\d{1,3}) tracks? tagged\)$"
)
_NONE: Final[re.Pattern[str]] = re.compile(r"^none reported\b")
# A track block's heading: exactly two spaces, as cyanrip prints it.
_TRACK_HEADING: Final[re.Pattern[str]] = re.compile(r"^  CD-TEXT:[ \t]*$")
# Any line that opens a track's block: `Track 3 info:` on -I, `Track 3 read …` in
# a rip's log. Only the number matters here.
_TRACK_OPENER: Final[re.Pattern[str]] = re.compile(r"^Track (?P<number>\d{1,3}) \S")
# One field: four spaces, a lower-case key, a colon, then the value after the
# alignment padding. The value runs to the end of the line, so the match is linear;
# its length is judged in code (`_kept_value`), where an over-long one is logged.
_FIELD: Final[re.Pattern[str]] = re.compile(
    r"^ {4}(?P<key>[a-z_]{1,16}):(?: +(?P<value>[^\n]*))?$"
)


def _kept_value(key: str, raw: str, where: str) -> str:
    """``raw`` as a value to keep, or "" (logged) when it is not the disc's text."""
    value = raw.strip(" \t")
    if not value:
        return ""
    if len(value) > MAX_VALUE_CHARS:
        log.warning(
            "CD-TEXT %s %s is %d characters, longer than any disc's text; not kept",
            where,
            key,
            len(value),
        )
        return ""
    screened = inbound_text.screen_line(value)
    if screened.flagged:
        log.warning(
            "CD-TEXT %s %s reads %r, which carries a control or undecodable "
            "character; not kept, since it is not the disc's text as written",
            where,
            key,
            screened.text,
        )
        return ""
    return value


class _Reader:
    """The line-by-line state of one parse. Private; :func:`parse_cd_text` drives it."""

    def __init__(self) -> None:
        self.headers: int = 0
        self.state: str = CD_TEXT_NOT_PRESENT
        self.language: str = ""
        self.claimed: int | None = None
        self.disc: dict[str, str] = {}
        self.tracks: dict[int, dict[str, str]] = {}
        # Tracks whose block was printed twice: neither copy can be preferred.
        self.doubled: set[int] = set()
        self.track: int | None = None
        # Which block a field line belongs to: "disc", a track number, or None.
        self.block: str | int | None = None

    def header(self, value: str) -> None:
        self.headers += 1
        self.block = None
        present = _PRESENT.match(value)
        if present is not None:
            self.state = CD_TEXT_PRESENT
            self.language = present.group("language")
            self.claimed = int(present.group("tagged"))
            self.block = "disc"
        elif _NONE.match(value):
            self.state = CD_TEXT_NONE
        else:
            self.state = CD_TEXT_UNRECOGNISED
            log.warning(
                "cyanrip's CD-TEXT: line reads %r, in no shape this build knows; "
                "the disc's CD-TEXT is not read",
                inbound_text.screen_line(value).text,
            )

    def heading(self) -> None:
        if self.track is None:
            self.block = None
            return
        if self.track in self.tracks:
            self.doubled.add(self.track)
        self.tracks[self.track] = {}
        self.block = self.track

    def field(self, key: str, raw: str) -> None:
        if key not in KEYS:
            log.info("CD-TEXT key %r is not one libcdio names; skipped", key)
            return
        if self.block == "disc":
            where, target = "disc", self.disc
        elif isinstance(self.block, int):
            where, target = f"track {self.block}", self.tracks[self.block]
        else:
            return
        if key in target:
            log.warning("CD-TEXT %s printed %s twice; the first is kept", where, key)
            return
        value = _kept_value(key, raw, where)
        if value:
            target[key] = value

    def line(self, line: str) -> None:
        header = _HEADER.match(line)
        if header is not None:
            self.header(header.group("value").rstrip(" \t"))
            return
        opener = _TRACK_OPENER.match(line)
        if opener is not None:
            self.track = int(opener.group("number"))
            self.block = None
            return
        if _TRACK_HEADING.match(line):
            self.heading()
            return
        found = _FIELD.match(line) if self.block is not None else None
        if found is not None:
            self.field(found.group("key"), found.group("value") or "")
            return
        # Anything else (a blank line, the next row) ends the block.
        self.block = None

    def result(self) -> CdText:
        if self.headers > 1:
            log.warning(
                "cyanrip printed %d CD-TEXT: header lines where it prints one; an "
                "echoed value can forge one, so the disc's CD-TEXT is not read",
                self.headers,
            )
            return CdText(state=CD_TEXT_UNRECOGNISED)
        if self.state != CD_TEXT_PRESENT:
            # Track blocks without a `present` header are not trusted either.
            return CdText(state=self.state)
        for number in sorted(self.doubled):
            log.warning(
                "track %d printed its CD-TEXT block twice; neither is kept", number
            )
        tracks = tuple(
            (number, CdTextFields(**values))
            for number, values in self.tracks.items()
            if number not in self.doubled and values
        )
        return CdText(
            state=CD_TEXT_PRESENT,
            language=self.language,
            disc=CdTextFields(**self.disc),
            tracks=tracks,
            claimed_tracks_tagged=self.claimed,
        )


def parse_cd_text(text: object) -> CdText:
    """Read every ``CD-TEXT:`` line in ``text`` (a ``-I`` report or a rip's log).

    Pure and never raises (a parser of external output): a non-string reads as
    no line at all, and every odd shape is logged and left out rather than
    guessed at. See the module docstring for the states.
    """
    if not isinstance(text, str):
        return CdText()
    reader = _Reader()
    for line in text.splitlines():
        reader.line(line)
    return reader.result()
