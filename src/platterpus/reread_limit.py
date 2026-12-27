# SPDX-License-Identifier: GPL-3.0-only
"""Which limit stopped a ``-Z`` secure re-read: the repeat limit, or our time limit.

**Why this exists.** cyanrip's ``-Z N`` reads a track again and again until N + 1
reads agree. Every build stops trying at the repeat limit (``-r``), and the log
says so: ``Done; (repeat limit of 3 reads reached; at most 2 reads agreed)``, and
in the track block ``Secure re-read:  did NOT converge after 3 reads (repeat
limit hit)``. The cyanrip fork has a second limit from ``.28``, ``--reread-time-limit
SECONDS`` (their round 36 lap 10 S11,
``cyanrip@52501ed:docs/handshake/round-36-lap-10.md``), which our securing pass
sends to a build that lists it: after each whole-track read of a track that has not
converged, once its reads have taken SECONDS or more, no further read starts. Its
log shapes, verbatim from S11::

    Re-read limit:  600 s a track, checked between whole-track reads
    Done; (time limit of 600 s reached after 4 reads; at most 2 reads agreed)
      Secure re-read:  did NOT converge after 4 reads (time limit of 600 s reached)

The first is a disc header line below ``Retry limit:``, printed only when the
option is given. The second can carry the repeat limit's two clauses as they are
(``; last read %08X, not kept`` and ``; kept %08X, read %i time%s, which
AccurateRip matches at confidence %i``), which the parser already reads.

**The two limits mean different things, and the difference is the point.** A
track stopped at the repeat limit made N reads that did not agree enough: a fact
about how the drive read it. A track stopped at the time limit made as many reads
as WE allowed time for, and can stop after a single read, with nothing to agree
with: a fact about the limit we set, never about the disc. Both are "did not
converge", and the verdict stays exactly that (the parser's ``_SECURE_DONE_FAIL``
reads both as not converged, in the fail-safe direction). What this module adds
is WHICH limit, so the report and the EAC-layout log can say "stopped at our time
limit" instead of describing reads that disagreed.

**What the parser hands here.** Only text it has already claimed: a line its
``_SECURE_DONE_FAIL`` matched, the text of a ``Secure re-read:`` row it read as
not converged, and the value of a ``Re-read limit:`` line. So the patterns here
are FRAGMENT patterns, searched inside a claimed line, and a reworded clause
costs the detail, never the verdict.

**A third end, the person's request, which is not a limit** (cyanrip ``.39``
rebuilt, the fork's round 46 lap 3 S5 and S6; their US-76, our R49's *stop this
track*). Under ``--stop-track-file`` a ``-Z`` track the file names after one or
more whole reads keeps a read by the repeat limit's rules and ends on one
composed line, ``cyanrip@b01dfff0:src/cyanrip_main.c:2472-2503``::

    Done; (stopped on request between reads, after 1 whole read; at most 1 read agreed; kept B664A115, read 1 time)
    Done; (stopped on request during read 4, after 3 whole reads; at most 2 reads agreed; kept B664A115, read 2 times; last whole read 2FFECF45, not kept)
      Secure re-read:  did NOT converge after 3 reads (stopped on request)

(the row at ``cyanrip@b01dfff0:src/cyanrip_log.c:1107``, counting whole reads
only). It is recorded as :data:`STOPPED_BY_REQUEST`: the reads did not converge
(the verdict stays exactly that, as cyanrip's own ``Track N read with errors.``
says), and what ended them is the person's choice, never a fact about the disc
or the drive, so no surface calls it a limit, a failure or a drive fault, and
the *unreadable on this drive* verdict never counts it as a bound
(``unreadable_track``). ``.38`` and earlier print none of these; their logs read
exactly as before.

Pure, Qt-free, never raises. Imports nothing from the parser, so the parser and
:mod:`platterpus.parsers.rip_log` can take the dataclass from here without a
cycle.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final

from platterpus import diagnostics
from platterpus.safe_int import int_or_none

log = logging.getLogger(__name__)

#: The repeat limit (``-r``), which every build has.
STOPPED_BY_REPEAT_LIMIT: Final[str] = "repeat_limit"
#: The fork's proposed ``--reread-time-limit`` (round 36 lap 10 S11).
STOPPED_BY_TIME_LIMIT: Final[str] = "time_limit"
#: ``.39``'s ``--stop-track-file``: the person asked cyanrip to stop reading the
#: track (round 46 lap 3 S5). Not a limit: a choice.
STOPPED_BY_REQUEST: Final[str] = "request"
STOPPED_BY: Final[frozenset[str]] = frozenset(
    {STOPPED_BY_REPEAT_LIMIT, STOPPED_BY_TIME_LIMIT, STOPPED_BY_REQUEST}
)
#: Where a request landed, in the words the fork's record uses for the same fact
#: (``stopped_on_request``, ``cyanrip@b01dfff0:src/diagnostics.c:1003-1006``), so
#: the log's reading and the record's are compared on one key.
REQUEST_BETWEEN_READS: Final[str] = "between_reads"
REQUEST_DURING_READ: Final[str] = "during_read"

#: States of the ``Re-read limit:`` header line. ``read``: the seconds are known.
#: ``unrecognised``: the line is there in a wording this build does not know,
#: its value kept. ``not_present``: no line, which is every rip that did not set
#: the limit and every build before it. The last two are spelled as
#: ``parsers.rip_log``'s drive-fact states, so one word means one thing in the
#: report's ``rip`` block.
TIME_LIMIT_READ: Final[str] = "read"
TIME_LIMIT_UNRECOGNISED: Final[str] = "unrecognised"
TIME_LIMIT_NOT_PRESENT: Final[str] = "not_present"
TIME_LIMIT_STATES: Final[frozenset[str]] = frozenset(
    {TIME_LIMIT_READ, TIME_LIMIT_UNRECOGNISED, TIME_LIMIT_NOT_PRESENT}
)

# `\d{1,7}` seconds is a little over 115 days, far past any limit a person sets;
# the option takes a whole number from 1. Every number is bounded, so each
# pattern is linear on any input (`tests/test_regex_bounded_time.py`).
_TIME_LIMIT: Final[re.Pattern[str]] = re.compile(
    r"\btime limit of (?P<seconds>\d{1,7}) s reached\b"
)
# `repeat limit of 3 reads reached`, the older `hit repeat limit of 5`, and the
# track block's bare `(repeat limit hit)`, which names no count.
_REPEAT_LIMIT: Final[re.Pattern[str]] = re.compile(
    r"\brepeat limit\b(?: of (?P<limit>\d{1,6})\b)?"
)
# How many reads were made, where the line says: `after 4 reads`, or `.39`'s
# `after 3 whole reads` (a read stopped midway is not counted; S5).
_AFTER_READS: Final[re.Pattern[str]] = re.compile(
    r"\bafter (?P<reads>\d{1,6}) (?:whole )?reads?\b"
)
# `.39`'s `stopped on request`, on the `Done;` line with where it landed
# (`between reads` or `during read N`) and on the block's row without it.
_REQUEST: Final[re.Pattern[str]] = re.compile(
    r"\bstopped on request\b"
    r"(?: (?P<point>between reads\b|during read (?P<during>\d{1,6})\b))?"
)
# The `Re-read limit:` value: the seconds first, then whatever the fork says
# about when the limit is checked. Only the start is read, so a reworded trailer
# keeps the seconds.
_TIME_LIMIT_VALUE: Final[re.Pattern[str]] = re.compile(
    r"^(?P<seconds>\d{1,7}) s a track\b"
)

#: An unrecognised ``Re-read limit:`` value is kept, its head and tail, the cut
#: counted (`diagnostics.bounded_chars`).
_VALUE_HEAD: Final[int] = 80
_VALUE_TAIL: Final[int] = 40


@dataclass(frozen=True)
class RereadLimitStop:
    """WHICH limit stopped a ``-Z`` re-read that did not converge.

    ``kind`` is one of :data:`STOPPED_BY`. ``time_limit_seconds`` is the limit
    the line names, for the time limit only, and ``None`` for a zero the option
    cannot take. ``repeat_limit_reads`` is the ``-r`` count the repeat-limit line
    names, for the repeat limit only, and ``None`` where it names none (the
    block's ``(repeat limit hit)``). ``reads`` is how many reads were made, where
    the line says ``after N reads``.
    """

    kind: str
    time_limit_seconds: int | None = None
    repeat_limit_reads: int | None = None
    reads: int | None = None
    #: For :data:`STOPPED_BY_REQUEST` only: :data:`REQUEST_BETWEEN_READS` or
    #: :data:`REQUEST_DURING_READ` where the ``Done;`` line says, else "" (the
    #: block's row alone does not say).
    request_point: str = ""
    #: For :data:`STOPPED_BY_REQUEST` only: the read the request stopped midway,
    #: counting from 1 (``during read N``); ``None`` between reads, or unsaid.
    during_read: int | None = None


def limit_stop(claimed: str) -> RereadLimitStop | None:
    """Which limit a claimed ``-Z`` verdict names, or ``None``.

    ``claimed`` is a line the parser has already read as a not-converged verdict
    (see the module docstring). ``None`` when it names neither limit, or both: a
    contradiction is not resolved in either direction, since picking one would be
    us deciding which limit the ripper meant. Pure; never raises.
    """
    timed = _TIME_LIMIT.search(claimed)
    counted = _REPEAT_LIMIT.search(claimed)
    requested = _REQUEST.search(claimed)
    after = _AFTER_READS.search(claimed)
    reads = (
        int_or_none(after.group("reads"), field="cyanrip -Z reads made")
        if after
        else None
    )
    if requested and (timed or counted):
        log.warning(
            "cyanrip log: a -Z verdict names both a stop on request and a limit; "
            "recording neither: %r",
            diagnostics.bounded_chars(claimed, head=60, tail=60),
        )
        return None
    if requested:
        during = requested.group("during")
        point = requested.group("point") or ""
        return RereadLimitStop(
            kind=STOPPED_BY_REQUEST,
            reads=reads,
            request_point=(
                REQUEST_DURING_READ
                if point.startswith("during")
                else REQUEST_BETWEEN_READS
                if point
                else ""
            ),
            during_read=(
                int_or_none(during, field="cyanrip -Z read stopped") if during else None
            ),
        )
    if timed and counted:
        log.warning(
            "cyanrip log: a -Z verdict names both the time limit and the repeat "
            "limit; recording neither: %r",
            diagnostics.bounded_chars(claimed, head=60, tail=60),
        )
        return None
    if timed:
        seconds = int_or_none(timed.group("seconds"), field="cyanrip -Z time limit")
        return RereadLimitStop(
            kind=STOPPED_BY_TIME_LIMIT,
            time_limit_seconds=seconds if seconds else None,
            reads=reads,
        )
    if counted:
        limit = counted.group("limit")
        return RereadLimitStop(
            kind=STOPPED_BY_REPEAT_LIMIT,
            repeat_limit_reads=(
                int_or_none(limit, field="cyanrip -Z repeat limit") if limit else None
            ),
            reads=reads,
        )
    return None


def combined(buffered: RereadLimitStop | None, row: RereadLimitStop) -> RereadLimitStop:
    """The track block row's limit, with what the ``Done;`` line added to it.

    The row wins, as the parser's verdict does: it is the one form whose track is
    not in question. But the two lines state different halves of one fact (the
    ``Done;`` line names the repeat limit's count, the row only ``(repeat limit
    hit)``), so when both name the SAME limit, a number the row leaves unstated
    is taken from the line. When they name different limits, the row's stands
    alone. Pure.
    """
    if buffered is None or buffered.kind != row.kind:
        return row
    return RereadLimitStop(
        kind=row.kind,
        time_limit_seconds=_first(row.time_limit_seconds, buffered.time_limit_seconds),
        repeat_limit_reads=_first(row.repeat_limit_reads, buffered.repeat_limit_reads),
        reads=_first(row.reads, buffered.reads),
        request_point=row.request_point or buffered.request_point,
        during_read=_first(row.during_read, buffered.during_read),
    )


def _first(preferred: int | None, fallback: int | None) -> int | None:
    return preferred if preferred is not None else fallback


def time_limit_state(value: str) -> tuple[str, int | None, str]:
    """Read a ``Re-read limit:`` value as ``(state, seconds, text)``.

    ``600 s a track, checked between whole-track reads`` → ``("read", 600, "")``.
    Any value that does not begin with a whole number of seconds from 1 and ``s a
    track`` → ``("unrecognised", None, <the value, bounded>)``, and a warning in
    the log: the option takes a whole number from 1, so a zero is not a limit we
    can report. ``not_present`` (no line) is the caller's to decide.

    Pure apart from that warning; never raises.
    """
    text = value.strip()
    match = _TIME_LIMIT_VALUE.match(text)
    seconds = (
        int_or_none(match.group("seconds"), field="cyanrip Re-read limit")
        if match
        else None
    )
    if seconds:
        return TIME_LIMIT_READ, seconds, ""
    kept = diagnostics.bounded_chars(text, head=_VALUE_HEAD, tail=_VALUE_TAIL)
    log.warning(
        "cyanrip's Re-read limit: line reads %r, a wording this build does not "
        "recognise; recorded as unrecognised with the value kept",
        kept,
    )
    return TIME_LIMIT_UNRECOGNISED, None, kept


def stopped_by_time_limit(stop: object) -> bool:
    """True when ``stop`` (a track's ``secure_rerip_limit_stop``) is our time limit.

    False for the repeat limit and for ``None``, so every log filed so far, none
    of which names a time limit, reads as before. Never raises.
    """
    return getattr(stop, "kind", None) == STOPPED_BY_TIME_LIMIT


def stopped_on_request(stop: object) -> bool:
    """True when ``stop`` says the person asked cyanrip to stop reading the track.

    ``.39``'s ``--stop-track-file`` (round 46 lap 3 S5). False for either limit
    and for ``None``, so every log before ``.39`` reads as before. Never raises.
    """
    return getattr(stop, "kind", None) == STOPPED_BY_REQUEST


def request_words(stop: object) -> str:
    """``stopped on request during read 4, after 3 whole reads``, or "".

    The person's choice in cyanrip's own words, for every surface that names it
    (the EAC-layout log's ``Copy CRC`` line and the report's sentences), so the
    stop is said one way. "" for anything that is not a stop on request. Pure.
    """
    if not stopped_on_request(stop):
        return ""
    during = getattr(stop, "during_read", None)
    reads = getattr(stop, "reads", None)
    point = getattr(stop, "request_point", "")
    where = (
        f" during read {during}"
        if isinstance(during, int) and not isinstance(during, bool)
        else " between reads"
        if point == REQUEST_BETWEEN_READS
        else ""
    )
    whole = (
        f", after {reads} whole read{'' if reads == 1 else 's'}"
        if isinstance(reads, int) and not isinstance(reads, bool)
        else ""
    )
    return f"stopped on request{where}{whole}"
