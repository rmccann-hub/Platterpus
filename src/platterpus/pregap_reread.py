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

(indented four spaces, one line), ending in one of four outcomes:

* ``decided it`` -- the raw read named the sector, so the pre-gap is known; the
  track's ``Pregap source:`` then says a raw P-W re-read decided it;
* ``left it undecided`` -- every read was spent and the sector is still open;
* ``ended by a read the drive refused`` -- the drive refused a raw read, which
  ended the re-read early;
* ``decided it from N failed reads, each one bit from passing the CRC`` -- from
  ``.40`` (their round 47 lap 1 S6; ``cyanrip@9559c6fd:src/cyanrip_log.c:826-832``,
  the rule at ``src/pregap.c:462-493,924-933``). **No read passed.** At least three
  failing reads became, with one bit put back, that sector's own frame, all naming
  the same track. The log treats the pre-gap as decided, and so do we; but it rests
  on repaired frames, not on one that passed, so it is an outcome of its own with
  its count (:attr:`PregapReread.one_bit_reads`), never folded into ``decided it``.

**From** ``.41`` **it reads a stretch, not one sector alone** (their US-82, round 48
lap 1 S5; our R452): where the search leaves two to four sectors undecided, those are
read again too, and every form above says ``LSN 21078 to 21079`` where it said ``LSN
21078`` (``cyanrip@178ed480:src/cyanrip_log.c``, ``pregap_lsn_to``). One sector's line
is ``.40``'s to the letter. A stretch adds a fifth ending, where the raw reads settled
some of it and not where the pre-gap starts::

    left LSN 21079 undecided        left LSN 21079 to 21080 undecided

It is :data:`UNDECIDED` too, because the pre-gap is not known, and
:attr:`PregapReread.undecided_from` and ``undecided_to`` name what is left: the whole
stretch after ``left it undecided``, less after this one.

Until ``.40`` only a track block carried it, so a track not ripped had no record of
its re-read (their round 45 lap 9 S9); ``.40``'s disc-level ``Pregap re-reads:``
block gives every track's, word for word after ``track N: ``
(``parsers/cyanrip_disc_blocks.py``), read by the same :func:`read_reread`. An older build, or a search that decided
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
from platterpus.safe_int import int_or_none, present_int_or_none

#: The outcomes, as the fork's source spells them
#: (``cyanrip@6366c078:src/cyanrip_log.c:770``, ``:775`` and ``:780-781``; ``.40``'s
#: fourth carries a count, so :data:`_VALUE` reads it), each mapped to the short
#: token the report carries. The token is ours; the sentence is theirs and stays
#: in the log.
DECIDED: Final[str] = "decided"
UNDECIDED: Final[str] = "undecided"
REFUSED: Final[str] = "refused"
#: ``.40``: no read passed, and enough failing ones were one bit from passing.
DECIDED_ONE_BIT: Final[str] = "decided_one_bit"
#: The outcomes after which the pre-gap is known.
DECIDING: Final[frozenset[str]] = frozenset({DECIDED, DECIDED_ONE_BIT})
_OUTCOMES: Final[dict[str, str]] = {
    "decided it": DECIDED,
    "left it undecided": UNDECIDED,
    "ended by a read the drive refused": REFUSED,
}

#: The line's value exactly as the fork's source prints it: an LSN (``%i``, so a
#: sign is read rather than refused) or, from ``.41``, a stretch of them, three
#: non-negative ``%i`` counts, then one of the outcomes, ``.40``'s with a fourth
#: count and ``.41``'s with the sectors still open. A count of one is read in
#: either form, ``1 reads`` or ``1 read``: the fork's US-98 waits only for us to
#: read both (TASKS R486). Every number is bounded to nine digits, so the pattern
#: is linear on any input. Applied with ``fullmatch`` to a value capped in length.
_VALUE: Final[re.Pattern[str]] = re.compile(
    r"raw P-W of LSN (?P<lsn>-?\d{1,9})(?: to (?P<lsn_to>-?\d{1,9}))?: "
    r"(?P<reads>\d{1,9}) reads?; "
    r"(?P<crc_failed>\d{1,9}) failed the CRC; "
    r"(?P<other_sector>\d{1,9}) frames? (?:was|were) another sector's; "
    r"(?:(?P<outcome>decided it|left it undecided|ended by a read the drive refused)"
    r"|left LSN (?P<still_from>-?\d{1,9})(?: to (?P<still_to>-?\d{1,9}))? undecided"
    r"|decided it from (?P<one_bit>\d{1,9}) failed reads?, "
    r"each one bit from passing the CRC)"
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
#: longest the source can print, every number at nine digits, is under 200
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

    ``lsn`` is the sector the formatted-Q search left undecided, the first of them
    where ``.41`` read a stretch, and ``lsn_to`` the last, equal to ``lsn`` for one;
    ``reads`` how many raw P-W reads were made of them; ``crc_failed`` how many of those
    failed the Q CRC; ``other_sector`` how many frames passed it and named
    another sector; ``outcome`` one of :data:`DECIDED`, :data:`UNDECIDED`,
    :data:`REFUSED` or :data:`DECIDED_ONE_BIT`, and ``one_bit_reads`` that last
    one's count of failing reads one bit from passing (``None`` for every other).
    ``undecided_from`` and ``undecided_to`` are the first and last sector the line
    says are still open, both ``None`` unless ``outcome`` is :data:`UNDECIDED`.
    """

    lsn: int | None = None
    reads: int | None = None
    crc_failed: int | None = None
    other_sector: int | None = None
    outcome: str | None = None
    unrecognised: str = ""
    one_bit_reads: int | None = None
    lsn_to: int | None = None
    undecided_from: int | None = None
    undecided_to: int | None = None

    @property
    def state(self) -> str:
        """:data:`READ` or :data:`UNRECOGNISED`."""
        return UNRECOGNISED if self.unrecognised else READ


class PregapRereadBlock(TypedDict):
    """The report's per-track ``pregap_reread`` (schema 51; ``report_types``), and
    each row of ``rip.pregap_rereads`` (schema 58).

    Every field but ``state`` and ``summary`` is ``None`` when ``state`` is
    ``unrecognised``; ``unrecognised`` then holds the line's value.
    """

    state: str
    lsn: int | None
    reads: int | None
    crc_failed: int | None
    other_sector: int | None
    outcome: str | None
    #: v58: ``decided_one_bit``'s count; ``None`` for every other outcome.
    one_bit_reads: int | None
    #: v60: the last sector read again, equal to ``lsn`` for one; and the first and
    #: last still open after an ``undecided`` one, null for every other outcome.
    lsn_to: int | None
    undecided_from: int | None
    undecided_to: int | None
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
    # Printed by some forms only, so absent (None) for the others: not unusable.
    one_bit = present_int_or_none(
        match.group("one_bit"), field="Pregap re-read one-bit reads"
    )
    lsn_to = present_int_or_none(match.group("lsn_to"), field="Pregap re-read lsn_to")
    if lsn_to is None:  # one sector: its line names no end
        lsn_to = numbers["lsn"]
    still_from = present_int_or_none(
        match.group("still_from"), field="Pregap re-read still_from"
    )
    still_to = present_int_or_none(
        match.group("still_to"), field="Pregap re-read still_to"
    )
    outcome = _OUTCOMES.get(match.group("outcome") or "")
    if one_bit is not None:
        outcome = DECIDED_ONE_BIT
    elif still_from is not None:  # the fifth ending: less of the stretch is open
        outcome = UNDECIDED
        still_to = still_from if still_to is None else still_to
    elif outcome == UNDECIDED:  # all of it still is
        still_from, still_to = numbers["lsn"], lsn_to
    return PregapReread(
        lsn=numbers["lsn"],
        reads=numbers["reads"],
        crc_failed=numbers["crc_failed"],
        other_sector=numbers["other_sector"],
        outcome=outcome,
        one_bit_reads=one_bit,
        lsn_to=lsn_to,
        undecided_from=still_from,
        undecided_to=still_to,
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


#: The same for a stretch (``.41``), where what is decided is the pre-gap's start.
_STRETCH_WORDS: Final[dict[str, str]] = {
    DECIDED: "it decided where the pre-gap starts",
    UNDECIDED: "it left them undecided",
    REFUSED: "it ended at a read the drive refused",
}


def _lsns(first: int | None, last: int | None) -> str:
    """``LSN 21078``, or ``LSN 21078 to 21079`` for more than one sector."""
    return f"LSN {first}" if last in (None, first) else f"LSN {first} to {last}"


def _outcome_words(reread: PregapReread) -> str:
    """How :func:`describe` ends: what the re-read came to."""
    stretch = reread.lsn_to not in (None, reread.lsn)
    if reread.outcome == DECIDED_ONE_BIT:
        what = "where the pre-gap starts" if stretch else "the sector"
        # A stretch may have had reads that passed and did not settle its start.
        lead = (
            "the reads that passed did not, and" if stretch else "no read passed, and"
        )
        return (
            f"{lead} {reread.one_bit_reads} failed reads, each one bit "
            f"from passing the CRC, decided {what}"
        )
    if reread.outcome == UNDECIDED and (
        reread.undecided_from,
        reread.undecided_to,
    ) not in ((None, None), (reread.lsn, reread.lsn_to)):
        still = _lsns(reread.undecided_from, reread.undecided_to)
        return f"it settled some of them and left {still} undecided"
    if stretch:
        return _STRETCH_WORDS.get(reread.outcome or "", reread.outcome or "")
    return _OUTCOME_WORDS.get(reread.outcome or "", reread.outcome or "")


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
            f"a raw P-W re-read of {_lsns(reread.lsn, reread.lsn_to)}: "
            + _count(reread.reads, "read", "reads"),
            _count(reread.crc_failed, "failed the CRC", "failed the CRC"),
            _count(
                reread.other_sector,
                "frame answered for another sector",
                "frames answered for another sector",
            ),
            _outcome_words(reread),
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
        one_bit_reads=reread.one_bit_reads,
        lsn_to=reread.lsn_to,
        undecided_from=reread.undecided_from,
        undecided_to=reread.undecided_to,
        unrecognised=reread.unrecognised or None,
        summary=describe(reread),
    )
