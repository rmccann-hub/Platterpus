# SPDX-License-Identifier: GPL-3.0-only
"""``Accurate stream measured:``: what cyanrip found when it READ the disc to see.

**Why this exists.** ``Accurate stream:`` (``parsers/cyanrip_log.py``) is the
drive's own declaration, from its capabilities page: a claim, never a
measurement. From ``.38`` (``cyanrip@6366c078``, the fork's round 45 lap 9 S10,
their US-73 and our P3) cyanrip can measure it: under the long-only flag
``--measure-accurate-stream``, off by default, it reads one 25-sector span of
the disc's longest audio track five times, each read starting a sector earlier
and each after reading 1200 sectors past the span (so the drive's cache cannot
answer), and compares every re-read with the first byte for byte at every
whole-sample shift up to 1176 either way. It then prints ONE header line at
column 0, directly below ``Accurate stream:``
(``cyanrip@6366c078:src/cyanrip_log.c:1544-1551``), whose value is built by
``crip_stream_measured_text()`` (``cyanrip@6366c078:src/drive_caps.c:420-475``)::

    Accurate stream measured: 4 of 4 re-reads lined up byte for byte with the first read (5 reads of 25 sectors, starting 0 to 4 sectors before LSN 120000, each after reading 1200 sectors from LSN 120025)

or, with any of these clauses before the parenthesis (each ``; ``-joined;
``:450-470``): ``<n> started <s> sample(s) later|earlier`` (each shift once,
joined by ``, ``), ``<n> matched it at no shift up to 1176 samples either way``,
``<n> matched it at more than one shift, so cannot be placed``, ``<n> more took
under 6 ms, faster than a seek, so came from the drive's cache, and was|were not
compared``; or ``not measured: <reason>``, where the reason is one of ``all <n>
re-reads took under 6 ms, faster than a seek, so came from the drive's cache``
(with the parenthesis), ``a disc image has no drive to measure``, ``the reads
need an audio track of <n> sectors or more, and the disc has none``, ``out of
memory``, ``libcdio returned "<text>" reading <n> sector(s) at LSN <L>`` or ``the
run was stopped by a signal`` (none of the last five with it; ``:421-447``).

**The app's rips do not send the flag**, so an app rip's log has no such line
and this reads :data:`NOT_PRESENT`: nothing was measured, which is not "the drive
failed the measurement". Only a run that asks for it (the Full acceptance run's
drive step, or a hand-run cyanrip) prints one.

**A wording we do not know is kept, never dropped**: the value, bounded and
screened, as :data:`UNRECOGNISED`, and no number is invented for it. The
clauses after the first sentence are kept as cyanrip wrote them, a list of
strings, because their order and counts are cyanrip's statement; this module
does not re-derive a verdict from them.

Pure, Qt-free, never raises; imports nothing from the parser, so the parser and
:mod:`platterpus.parsers.rip_log` can take the dataclass from here without a
cycle. ``tests/test_accurate_stream_measured.py`` holds every form on the fork's
format strings, with a never-raises property.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final, TypedDict

from platterpus import diagnostics, inbound_text
from platterpus.safe_int import int_or_none

log = logging.getLogger(__name__)

#: The header line: the label at column 0, then the value. ``Accurate stream:``'s
#: own pattern is anchored on ``Accurate stream:`` and so never takes this line
#: (the word after ``stream`` is ``measured``, not the colon). Bounded value; no
#: lazy group before an end anchor (that pairing is quadratic on a run of blanks):
#: trailing blanks are stripped by the reader instead.
LINE: Final[re.Pattern[str]] = re.compile(
    r"^Accurate stream measured:[ \t]+(?P<value>\S[^\n]{0,1999})$"
)

#: The line said what the re-reads did: ``lined_up`` of ``total`` lined up.
MEASURED: Final[str] = "measured"
#: The line said ``not measured: <reason>``; :attr:`AccurateStreamMeasured.reason`
#: holds cyanrip's reason.
NOT_MEASURED: Final[str] = "not_measured"
#: A value in a wording this build does not know, kept in ``unrecognised``.
UNRECOGNISED: Final[str] = "unrecognised"
#: No line: the flag was not given (every app rip), or a build before ``.38``.
NOT_PRESENT: Final[str] = "not_present"
#: Every state :class:`AccurateStreamMeasured` can hold.
STATES: Final[frozenset[str]] = frozenset(
    {MEASURED, NOT_MEASURED, UNRECOGNISED, NOT_PRESENT}
)

#: The parenthesis every measured line, and the all-cached ``not measured``, ends
#: with (``cyanrip@6366c078:src/drive_caps.c:471-474``). Searched for at the END of
#: the value; it starts with ``(<digit>``, so a search is cheap at every position.
_TRAILER: Final[re.Pattern[str]] = re.compile(
    r" \((?P<reads>\d{1,3}) reads? of (?P<sectors>\d{1,6}) sectors?, starting 0 to "
    r"(?P<back>\d{1,3}) sectors? before LSN (?P<span_lsn>-?\d{1,9}), each after "
    r"reading (?P<flush_sectors>\d{1,9}) sectors? from LSN (?P<flush_lsn>-?\d{1,9})\)$"
)
#: The measured form's first sentence (``:450-452``): ``re-read`` is singular
#: when exactly one re-read was compared. Then zero or more ``; ``-led clauses.
_LINED_UP: Final[re.Pattern[str]] = re.compile(
    r"(?P<lined_up>\d{1,9}) of (?P<total>\d{1,9}) re-reads? lined up byte for byte "
    r"with the first read(?P<rest>(?:; [^;]+)*)"
)
_NOT_MEASURED_PREFIX: Final[str] = "not measured: "

#: A value longer than this is not a line the source prints (its buffer is 512
#: bytes, ``cyanrip@6366c078:src/cyanrip_log.c:1548``), so it is kept as
#: unrecognised without being matched.
MAX_VALUE_CHARS: Final[int] = 1024
_KEEP_HEAD: Final[int] = 300
_KEEP_TAIL: Final[int] = 120


@dataclass(frozen=True)
class AccurateStreamMeasured:
    """What the ``Accurate stream measured:`` line says; :data:`NOT_PRESENT` without one.

    ``lined_up`` and ``total`` are set only when the state is :data:`MEASURED`;
    ``clauses`` are the ``; ``-joined clauses after the first sentence, as cyanrip
    wrote them (the shifts, the no-match and cannot-be-placed counts, the cached
    re-reads). ``reason`` is cyanrip's words after ``not measured: ``. The span
    fields come from the closing parenthesis, where it was printed: the LSN the
    first read started at (``span_lsn``) and the read that preceded each one
    (``flush_sectors`` from ``flush_lsn``).
    """

    state: str = NOT_PRESENT
    lined_up: int | None = None
    total: int | None = None
    clauses: tuple[str, ...] = ()
    reason: str = ""
    span_lsn: int | None = None
    flush_sectors: int | None = None
    flush_lsn: int | None = None
    #: The value, bounded and screened, for a wording this build does not read.
    unrecognised: str = ""


class AccurateStreamMeasuredBlock(TypedDict):
    """``rip.accurate_stream_measured`` (schema v51, an addition)."""

    #: :data:`STATES`.
    state: str
    lined_up: int | None
    total: int | None
    #: The clauses after the first sentence, cyanrip's words; ``[]`` when none.
    clauses: list[str]
    #: cyanrip's reason after ``not measured:``; else null.
    reason: str | None
    span_lsn: int | None
    flush_sectors: int | None
    flush_lsn: int | None
    unrecognised: str | None
    #: One plain sentence saying what the line means.
    sentence: str


def _kept(value: str) -> str:
    """``value`` bounded and screened, for a wording we do not recognise."""
    bounded = diagnostics.bounded_chars(value, head=_KEEP_HEAD, tail=_KEEP_TAIL)
    return inbound_text.screen_line(bounded).text or "(an empty value)"


def _unrecognised(text: str) -> AccurateStreamMeasured:
    kept = _kept(text)
    log.warning(
        "cyanrip's Accurate stream measured: line reads %r, a wording this build "
        "does not recognise; recorded as unrecognised with the value kept",
        kept,
    )
    return AccurateStreamMeasured(state=UNRECOGNISED, unrecognised=kept)


def read_measured(value: object) -> AccurateStreamMeasured:
    """Read an ``Accurate stream measured:`` value. Never raises.

    ``value`` is everything after the label. Anything but the source's own
    wordings, a non-string included, is :data:`UNRECOGNISED`, kept and logged.
    """
    if not isinstance(value, str):
        return _unrecognised(repr(value))
    text = value.strip()
    if not text or len(text) > MAX_VALUE_CHARS:
        return _unrecognised(text)
    span_lsn: int | None = None
    flush_sectors: int | None = None
    flush_lsn: int | None = None
    body = text
    trailer = _TRAILER.search(text)
    if trailer is not None:
        body = text[: trailer.start()]
        span_lsn = int_or_none(trailer.group("span_lsn"), field="measured span LSN")
        flush_sectors = int_or_none(
            trailer.group("flush_sectors"), field="measured flush sectors"
        )
        flush_lsn = int_or_none(trailer.group("flush_lsn"), field="measured flush LSN")
    if body.startswith(_NOT_MEASURED_PREFIX) and len(body) > len(_NOT_MEASURED_PREFIX):
        return AccurateStreamMeasured(
            state=NOT_MEASURED,
            reason=_kept(body[len(_NOT_MEASURED_PREFIX) :]),
            span_lsn=span_lsn,
            flush_sectors=flush_sectors,
            flush_lsn=flush_lsn,
        )
    match = _LINED_UP.fullmatch(body)
    if match is None:
        return _unrecognised(text)
    lined_up = int_or_none(match.group("lined_up"), field="measured lined up")
    total = int_or_none(match.group("total"), field="measured re-reads")
    if lined_up is None or total is None:  # unreachable with the bounded pattern
        return _unrecognised(text)
    rest = match.group("rest")
    clauses = tuple(part for part in rest.split("; ") if part) if rest else ()
    return AccurateStreamMeasured(
        state=MEASURED,
        lined_up=lined_up,
        total=total,
        clauses=clauses,
        span_lsn=span_lsn,
        flush_sectors=flush_sectors,
        flush_lsn=flush_lsn,
    )


def _sentence(measured: AccurateStreamMeasured) -> str:
    if measured.state == MEASURED:
        tail = f" ({'; '.join(measured.clauses)})" if measured.clauses else ""
        return (
            f"cyanrip read one span of the disc again and {measured.lined_up} of "
            f"{measured.total} re-reads lined up byte for byte with the first "
            f"read{tail}: a measurement of this drive's accurate stream, beside "
            "what its capabilities page declares."
        )
    if measured.state == NOT_MEASURED:
        return f"cyanrip was asked to measure accurate stream and did not: {measured.reason}."
    if measured.state == UNRECOGNISED:
        return (
            f"cyanrip's Accurate stream measured: line reads {measured.unrecognised!r}, "
            "a wording this release does not know; the measurement is not determined."
        )
    return (
        "No Accurate stream measured: line: cyanrip was not asked to measure "
        "accurate stream (--measure-accurate-stream), or the build cannot."
    )


def _int_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def report_block(measured: object) -> AccurateStreamMeasuredBlock:
    """``rip.accurate_stream_measured`` from the parsed log's field. Never raises.

    Takes ``object`` because the report reads the log with ``getattr``: anything
    that is not an :class:`AccurateStreamMeasured` is :data:`NOT_PRESENT`.
    """
    if not isinstance(measured, AccurateStreamMeasured) or measured.state not in STATES:
        measured = AccurateStreamMeasured()
    return AccurateStreamMeasuredBlock(
        state=measured.state,
        lined_up=_int_or_none(measured.lined_up),
        total=_int_or_none(measured.total),
        clauses=[c for c in measured.clauses if isinstance(c, str)],
        reason=measured.reason or None,
        span_lsn=_int_or_none(measured.span_lsn),
        flush_sectors=_int_or_none(measured.flush_sectors),
        flush_lsn=_int_or_none(measured.flush_lsn),
        unrecognised=measured.unrecognised or None,
        sentence=_sentence(measured),
    )
