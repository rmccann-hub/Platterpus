# SPDX-License-Identifier: GPL-3.0-only
"""Which tracks of a rip were read until a database agreed (TASKS R472, KDD-55).

**The rule it serves.** The owner, 2026-12-28: *"what happenes if we are the master
application submitting to these sourced? how do we get to be archival quality?"* A
database's confidence counts readings made by people who did not know its answer. A
read we kept BECAUSE it matched is right, as nearly as can be proven, and it is not
one more reading: the database chose it. Sent back, the count goes up and nothing
was witnessed.

**What the rip of 2026-12-27 showed.** It was marked fit to submit. Track 5 was the
eleventh of its single re-reads, kept because AccurateRip matched it after ten that
did not, and track 3 was kept at the read limit for the same reason
(``docs/handshake/artifactsround48onedisc1227/round48onedisc1227wholediscreport.json``).

**What counts as chosen by a database**, from the report's own fields:

* the ripper kept it at its read limit for AccurateRip's match, or AccurateRip ended
  the reads after overruling an agreement (``track_record``'s kinds);
* one of our single re-reads was kept (the same, one read at a time);
* the pass that reads a track again replaced the first read for AccurateRip's reason,
  and its own reads had not agreed (``read_speed.retried_tracks``).

**What does not.** A first read, whatever a database says of it afterwards. A re-read
whose reads agreed: the agreement chose it, and it would have been kept in silence.
Being read again because a database did NOT match is not being chosen by it either;
what was kept, and why, is the question.

A repaired track is left to the rule that refuses repairs. A track whose record is
missing, or whose reads were judged by a ripper build this release cannot read, is
*unknown*, and unknown is never a pass.

Pure: reads a report, imports no adapter, never raises (property-tested in
``tests/test_read_choice.py``).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus.track_record import (
    RECORD_AR_GUIDED,
    RECORD_CHASE,
    RECORD_FIRST_READ,
    RECORD_KEPT_AT_LIMIT,
    RECORD_NOT_VERIFIED,
    RECORD_REBUILT,
    RECORD_REPAIRED,
    RECORD_REREAD,
)
from platterpus.track_record_sources import ar_guided_convergence
from platterpus.verdict import REREAD_KEPT_FOR_ACCURATERIP

#: The kinds of record that say a database's match chose the read.
CHOSEN_BY_A_DATABASE: Final[frozenset[str]] = frozenset(
    {RECORD_KEPT_AT_LIMIT, RECORD_AR_GUIDED, RECORD_CHASE, RECORD_REBUILT}
)

#: The kinds that say it did not. ``reread`` is here with two conditions, below;
#: ``repaired`` is another rule's business, and is not refused twice.
NOT_CHOSEN_BY_A_DATABASE: Final[frozenset[str]] = frozenset(
    {RECORD_FIRST_READ, RECORD_REREAD, RECORD_NOT_VERIFIED, RECORD_REPAIRED}
)


@dataclass(frozen=True)
class ReadChoices:
    """The track numbers a database chose, and those nothing says it of."""

    chosen: tuple[int, ...] = ()
    unknown: tuple[int, ...] = ()


def _map(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _replaced_for_accuraterip(report: Mapping[str, object]) -> frozenset[int]:
    """Tracks a later pass replaced for AccurateRip's reason, its reads not agreeing."""
    entries = _map(report.get("read_speed")).get("retried_tracks")
    found: set[int] = set()
    for entry in entries if isinstance(entries, list) else []:
        block = _map(entry)
        number = _whole(block.get("track"))
        if (
            number is not None
            and block.get("replaced_because") == REREAD_KEPT_FOR_ACCURATERIP
            and block.get("converged") is not True
        ):
            found.add(number)
    return frozenset(found)


def read_choices(report: object) -> ReadChoices:
    """Which audio tracks' kept reads a database chose (module docstring).

    ``report`` is the rip report as a mapping. Never raises, whatever it is given: a
    report that lists no tracks names none, and the callers refuse that by itself.
    """
    blocks = _map(report)
    tracks = blocks.get("tracks")
    replaced = _replaced_for_accuraterip(blocks)
    version = blocks.get("log_creator")
    # Which read a build kept, and why, is in its log's words; `None` is a build whose
    # words this release has not learned.
    unread_build = (
        ar_guided_convergence(None, version if isinstance(version, str) else "") is None
    )
    chosen: list[int] = []
    unknown: list[int] = []
    for index, entry in enumerate(tracks if isinstance(tracks, list) else [], start=1):
        track = _map(entry)
        if track.get("data_crc32") is not None:
            continue  # a data track is in neither database
        named = _whole(track.get("number"))
        number = index if named is None else named
        record = _map(track.get("record"))
        kind = record.get("kind")
        if record.get("repaired") is True or kind == RECORD_REPAIRED:
            continue
        if not isinstance(kind, str):
            unknown.append(number)
        elif kind in CHOSEN_BY_A_DATABASE or number in replaced:
            chosen.append(number)
        elif kind not in NOT_CHOSEN_BY_A_DATABASE or (
            kind == RECORD_REREAD and unread_build
        ):
            unknown.append(number)
    return ReadChoices(tuple(chosen), tuple(unknown))
