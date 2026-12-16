# SPDX-License-Identifier: GPL-3.0-only
"""The two per-track keys the fork's ``-j`` record gains at ``cyanrip-diagnostics/17``.

**What they are** (cyanrip ``.39`` rebuilt, the fork's round 46 lap 3 S8; their
``--stop-track-file``, our *stop this track*, TASKS R49):

* ``stopped_on_request``: where the person's stop file ended the track's reads,
  ``between_reads`` or ``during_read`` of a ``-Z`` track, which kept a whole read,
  or ``before_a_whole_read``, which left the track unripped; ``null`` when no
  request did (``cyanrip@b01dfff0:src/diagnostics.c:1002-1010``).
* ``stopped_read``: the read a request stopped midway, ``{"read": 3, "began":
  "2027-01-15T08:01:00Z", "us": 1234567}``, its number counting from 1, when it
  began in UTC and how long it had run in microseconds; ``null`` when none was
  stopped midway, between reads too (``:1011-1020``; their ``tests/diagrecord.c``
  pins the layout).

**Why a module of its own.** :mod:`platterpus.record_track_v11` reads ``/11``'s
two keys and is one job; these two are another round's, about the person's stop,
and the log's reading of the same fact lives in :mod:`platterpus.reread_limit`
(its ``REQUEST_*`` words are the record's own, so the two are compared on one
key). Rejected homes: ``record_reads.py`` (one entry per distinct read, not per
track) and ``isrc_provenance.py`` (the row's one reader, which hands each key to
its own module).

**Tri-state, as every record key here.** ``not_present``: the key is absent
(``/16`` and earlier). ``not_stated``: ``null``. ``read``: a value we can read.
``unrecognised``: a value of the wrong type, or a word outside the three. Never a
negative for something we could not read.

Read once with the rest of the row, by :func:`platterpus.isrc_provenance.parse_isrcs`.
Pure, Qt-free, never raises.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus import inbound_text, kept_read
from platterpus.report_types import StoppedReadEntry
from platterpus.reread_limit import REQUEST_BETWEEN_READS, REQUEST_DURING_READ

#: The record's keys, spelled once.
STOPPED_ON_REQUEST_KEY: Final[str] = "stopped_on_request"
STOPPED_READ_KEY: Final[str] = "stopped_read"

#: The third word: the track was not ripped (the log's ``Track N not read whole``).
BEFORE_A_WHOLE_READ: Final[str] = "before_a_whole_read"
#: Every word the record gives, in the order of the fork's enum
#: (``cyanrip@b01dfff0:src/cyanrip_main.h:381-386``).
STOPPED_ON_REQUEST_WORDS: Final[tuple[str, ...]] = (
    REQUEST_BETWEEN_READS,
    REQUEST_DURING_READ,
    BEFORE_A_WHOLE_READ,
)

READ: Final[str] = kept_read.READ
NOT_PRESENT: Final[str] = kept_read.NOT_PRESENT
NOT_STATED: Final[str] = "not_stated"
UNRECOGNISED: Final[str] = kept_read.UNRECOGNISED
STATES: Final[frozenset[str]] = frozenset({READ, NOT_PRESENT, NOT_STATED, UNRECOGNISED})

#: An unrecognised word is kept, cut past this many characters, the cut counted.
MAX_VALUE_CHARS: Final[int] = 64


@dataclass(frozen=True)
class StoppedRead:
    """The read a request stopped midway. ``None`` is a field we could not read."""

    read: int | None
    began: str | None
    us: int | None


@dataclass(frozen=True)
class TrackRecordV17:
    """One ``track_state`` row's two ``/17`` keys, as the record states them."""

    #: One of :data:`STOPPED_ON_REQUEST_WORDS` when ``read``; for
    #: ``unrecognised``, the value as stated (screened and bounded); else None.
    stopped_on_request: str | None = None
    stopped_on_request_state: str = NOT_PRESENT
    stopped_read: StoppedRead | None = None
    stopped_read_state: str = NOT_PRESENT


def parse_row(row: Mapping[str, object]) -> TrackRecordV17:
    """The two ``/17`` keys of one ``track_state`` row. Pure; never raises."""
    try:
        word, word_state = _stopped_on_request(row)
        read, read_state = _stopped_read(row)
    except (AttributeError, TypeError):
        return TrackRecordV17(
            stopped_on_request_state=UNRECOGNISED, stopped_read_state=UNRECOGNISED
        )
    return TrackRecordV17(
        stopped_on_request=word,
        stopped_on_request_state=word_state,
        stopped_read=read,
        stopped_read_state=read_state,
    )


def _stopped_on_request(row: Mapping[str, object]) -> tuple[str | None, str]:
    if STOPPED_ON_REQUEST_KEY not in row:
        return None, NOT_PRESENT
    value = row.get(STOPPED_ON_REQUEST_KEY)
    if value is None:
        return None, NOT_STATED
    if not isinstance(value, str):
        return None, UNRECOGNISED
    if value in STOPPED_ON_REQUEST_WORDS:
        return value, READ
    text = inbound_text.screen_line(value).text
    if len(text) > MAX_VALUE_CHARS:
        cut = len(text) - MAX_VALUE_CHARS
        text = f"{text[:MAX_VALUE_CHARS]}… [{cut} more characters]"
    return text, UNRECOGNISED


def _stopped_read(row: Mapping[str, object]) -> tuple[StoppedRead | None, str]:
    if STOPPED_READ_KEY not in row:
        return None, NOT_PRESENT
    value = row.get(STOPPED_READ_KEY)
    if value is None:
        return None, NOT_STATED
    if not isinstance(value, Mapping):
        return None, UNRECOGNISED
    number = value.get("read")
    read = (
        number
        if isinstance(number, int) and not isinstance(number, bool) and number >= 1
        else None
    )
    state, instant = kept_read.instant_state(value.get("began"))
    began = instant if state == kept_read.READ else None
    us = value.get("us")
    micros = (
        us if isinstance(us, int) and not isinstance(us, bool) and us >= 0 else None
    )
    found = StoppedRead(read=read, began=began, us=micros)
    whole = read is not None and began is not None and micros is not None
    return found, READ if whole else UNRECOGNISED


def stopped_read_entry(read: StoppedRead | None) -> StoppedReadEntry | None:
    """The report's ``stopped_read``, or None when the record gave none."""
    if read is None:
        return None
    return {"read": read.read, "began": read.began, "us": read.us}
