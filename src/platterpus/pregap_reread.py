# SPDX-License-Identifier: GPL-3.0-only
"""What the ripper's raw P-W re-read of an undecided pre-gap sector came to.

**Why this exists.** cyanrip's sub-channel pre-gap search reads the Q channel
"formatted", the drive's own rendering of it (READ CD sub-channel selection
``010b``), and on the reference disc's track 9 it can narrow the pre-gap down to
one sector and still not decide it: the ``Pregap search:`` line then ends
``; LSN A to B undecided`` (:mod:`platterpus.pregap_search`). From ``.38``
(``cyanrip@6366c078``, the fork's round 45 lap 9 S9, their US-72 and our F2)
cyanrip reads that one sector again by another method, as **raw P-W**
(selection ``001b``, Q taken from bit 6 of each of the 96 bytes), with the
search's own retries, and prints what those reads saw directly below
``Pregap search:`` in the track block
(``cyanrip@6366c078:src/cyanrip_log.c:768-783``)::

    Pregap re-read: raw P-W of LSN 145567: 207 reads; 207 failed the CRC; 0 frames were another sector's; left it undecided

(indented four spaces, one line), ending in one of three outcomes:

* ``decided it`` -- the raw read named the sector, so the pre-gap is known; the
  track's ``Pregap source:`` then says a raw P-W re-read decided it;
* ``left it undecided`` -- every read was spent and the sector is still open;
* ``ended by a read the drive refused`` -- the drive refused a raw read, which
  ended the re-read early.

Only a track block carries it: a track not ripped has no block, so it has no
record of the re-read (their S9). An older build, or a search that decided
without help, prints no line, so the parse holds ``None``: **absence is not "no
re-read was needed"**, only "no line".

**A wording we do not know is kept, never dropped.** The whole value, bounded
(head and tail, the cut counted) and screened (:mod:`platterpus.inbound_text`),
goes into :attr:`PregapReread.unrecognised`, and no count is invented for it --
the same contract :mod:`platterpus.pregap_search` keeps for its line.

Pure, Qt-free, never raises; imports nothing from the parser, so the parser and
:mod:`platterpus.parsers.rip_log` can take the dataclass from here without a
cycle. ``tests/test_pregap_reread.py`` holds every form on the fork's exact text,
with a never-raises property.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, TypedDict

from platterpus import diagnostics, inbound_text
from platterpus.safe_int import int_or_none

#: The three outcomes, as the fork's source spells them
#: (``cyanrip@6366c078:src/cyanrip_log.c:770``, ``:775`` and ``:780-781``), each
#: mapped to the short token the report carries. The token is ours; the
#: sentence is theirs and stays in the log.
DECIDED: Final[str] = "decided"
UNDECIDED: Final[str] = "undecided"
REFUSED: Final[str] = "refused"
_OUTCOMES: Final[dict[str, str]] = {
    "decided it": DECIDED,
    "left it undecided": UNDECIDED,
    "ended by a read the drive refused": REFUSED,
}

#: The line's value exactly as the fork's source prints it: an LSN (``%i``, so a
#: sign is read rather than refused), three non-negative ``%i`` counts, then one
#: of the three outcomes. Every number is bounded to nine digits, so the pattern
#: is linear on any input. Applied with ``fullmatch`` to a value capped in
#: length.
_VALUE: Final[re.Pattern[str]] = re.compile(
    r"raw P-W of LSN (?P<lsn>-?\d{1,9}): "
    r"(?P<reads>\d{1,9}) reads; "
    r"(?P<crc_failed>\d{1,9}) failed the CRC; "
    r"(?P<other_sector>\d{1,9}) frames were another sector's; "
    r"(?P<outcome>decided it|left it undecided|ended by a read the drive refused)"
)

#: The line in the track block: indented, the label, then the value taken whole
#: and read by :func:`read_reread`. Unbounded on the value on purpose, and still
#: linear: nothing before ``.*`` can match what it does. A reworded value is
#: still claimed by this label, and kept as unrecognised, rather than falling
#: into the parser's skimmed residue.
LINE: Final[re.Pattern[str]] = re.compile(
    r"^\s{1,8}Pregap re-read:\s{1,8}(?P<value>\S.*)$"
)

#: A value longer than this is not the line above whatever it holds (the
#: longest the source can print, every number at nine digits, is under 160
#: characters), so it is kept as unrecognised without being matched.
MAX_VALUE_CHARS: Final[int] = 300

_KEEP_HEAD: Final[int] = 200
_KEEP_TAIL: Final[int] = 100

#: The two states a re-read line can be read into; no line is ``None``.
READ: Final[str] = "read"
UNRECOGNISED: Final[str] = "unrecognised"


@dataclass(frozen=True)
class PregapReread:
    """One track's ``Pregap re-read:`` line, read.

    When :attr:`unrecognised` is ``""`` the line was read and every field is
    set; otherwise it holds the line's value (bounded, screened) and every
    other field is ``None``, because a count we did not read is not a zero.

    ``lsn`` is the one sector the formatted-Q search left undecided; ``reads``
    how many raw P-W reads were made of it; ``crc_failed`` how many of those
    failed the Q CRC; ``other_sector`` how many frames passed it and named
    another sector; ``outcome`` one of :data:`DECIDED`, :data:`UNDECIDED` or
    :data:`REFUSED`.
    """

    lsn: int | None = None
    reads: int | None = None
    crc_failed: int | None = None
    other_sector: int | None = None
    outcome: str | None = None
    unrecognised: str = ""

    @property
    def state(self) -> str:
        """:data:`READ` or :data:`UNRECOGNISED`."""
        return UNRECOGNISED if self.unrecognised else READ


class PregapRereadBlock(TypedDict):
    """The report's per-track ``pregap_reread`` (schema 51; ``report_types``).

    Every field but ``state`` and ``summary`` is ``None`` when ``state`` is
    ``unrecognised``; ``unrecognised`` then holds the line's value.
    """

    state: str
    lsn: int | None
    reads: int | None
    crc_failed: int | None
    other_sector: int | None
    outcome: str | None
    unrecognised: str | None
    summary: str


def _kept(value: str) -> str:
    """``value`` bounded and screened, for a wording we do not recognise."""
    bounded = diagnostics.bounded_chars(value, head=_KEEP_HEAD, tail=_KEEP_TAIL)
    return inbound_text.screen_line(bounded).text or "(an empty value)"


def read_reread(value: object) -> PregapReread:
    """The ``Pregap re-read:`` line's value as a :class:`PregapReread`. Never raises.

    ``value`` is everything after the label. Anything but the source's own
    wording, a non-string included, is :data:`UNRECOGNISED`, kept rather than
    dropped; the parser logs it.
    """
    if not isinstance(value, str):
        return PregapReread(unrecognised=_kept(repr(value)))
    text = value.strip()
    if len(text) > MAX_VALUE_CHARS:
        return PregapReread(unrecognised=_kept(text))
    match = _VALUE.fullmatch(text)
    if match is None:
        return PregapReread(unrecognised=_kept(text))
    numbers: dict[str, int] = {}
    for name in ("lsn", "reads", "crc_failed", "other_sector"):
        number = int_or_none(match.group(name), field=f"Pregap re-read {name}")
        if number is None:  # unreachable with the bounded pattern; kept honest
            return PregapReread(unrecognised=_kept(text))
        numbers[name] = number
    return PregapReread(
        lsn=numbers["lsn"],
        reads=numbers["reads"],
        crc_failed=numbers["crc_failed"],
        other_sector=numbers["other_sector"],
        outcome=_OUTCOMES.get(match.group("outcome")),
    )


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


#: How :func:`describe` ends, per outcome: what the re-read came to, in words a
#: person reads beside the search's own counts.
_OUTCOME_WORDS: Final[dict[str, str]] = {
    DECIDED: "it decided the sector",
    UNDECIDED: "it left the sector undecided",
    REFUSED: "it ended at a read the drive refused",
}


def describe(reread: PregapReread | None) -> str:
    """The re-read as a person reads it, or ``""`` for no line. Never raises.

    Always names the CRC and other-sector counts, even at zero, since a zero is
    what rules a cause out (the same reason :func:`pregap_search.describe`
    always names its two).
    """
    if reread is None:
        return ""
    if reread.unrecognised:
        return (
            "the raw P-W re-read's line, in a wording this version does not read: "
            f"{reread.unrecognised}"
        )
    if (
        reread.lsn is None
        or reread.reads is None
        or reread.crc_failed is None
        or reread.other_sector is None
        or reread.outcome is None
    ):
        return ""
    return "; ".join(
        (
            f"a raw P-W re-read of LSN {reread.lsn}: "
            + _count(reread.reads, "read", "reads"),
            _count(reread.crc_failed, "failed the CRC", "failed the CRC"),
            _count(
                reread.other_sector,
                "frame answered for another sector",
                "frames answered for another sector",
            ),
            _OUTCOME_WORDS.get(reread.outcome, reread.outcome),
        )
    )


def report_block(reread: object) -> PregapRereadBlock | None:
    """The report's ``pregap_reread`` for one track, or ``None`` for no line.

    Takes ``object`` because the report reads the track with ``getattr``:
    anything that is not a :class:`PregapReread` is written as "not stated"
    rather than as something that looks like a measurement. Never raises.
    """
    if not isinstance(reread, PregapReread):
        return None
    return PregapRereadBlock(
        state=reread.state,
        lsn=reread.lsn,
        reads=reread.reads,
        crc_failed=reread.crc_failed,
        other_sector=reread.other_sector,
        outcome=reread.outcome,
        unrecognised=reread.unrecognised or None,
        summary=describe(reread),
    )
