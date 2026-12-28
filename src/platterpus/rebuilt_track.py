# SPDX-License-Identifier: GPL-3.0-only
"""What a rebuilt track is, and how the log and the report say it (TASKS R448).

A track put together from several reads is not any one of them, and no log of the
ripper's describes it: its logs describe the reads. So the track's record carries this
beside its checksums, and every surface that says how a copy was read says it from
here: the EAC-layout log's ``Proof:`` and ``Record:`` rows, the addendum to the
ripper's log, and the report.

Pure data and words. The arithmetic is ``rebuild_from_reads``'s, which needs numpy;
this module does not, so the parsers' data types can hold it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

#: How many of the disputed seconds a sentence names; the report has them all.
_NAMED: int = 8


@dataclass(frozen=True)
class RebuiltSecond:
    """Where one second the reads disputed was taken from."""

    second: int  # counted from 0, as the ripper's log counts
    ways: int  # how many different ways the reads gave it
    reads: tuple[str, ...]  # the reads that gave the way that was taken


@dataclass(frozen=True)
class RebuiltFrom:
    """How many reads a track was put together from, and which gave what."""

    reads: int
    mixes: int
    seconds: tuple[RebuiltSecond, ...] = ()


def _plural(count: int, word: str) -> str:
    return f"{count:,} {word}{'' if count == 1 else 's'}"


def seconds_text(seconds: tuple[RebuiltSecond, ...]) -> str:
    """``245 (4:05), 251 (4:11) and 252 (4:12)``; the first eight, then how many more."""
    named = [
        f"{s.second} ({s.second // 60}:{s.second % 60:02d})" for s in seconds[:_NAMED]
    ]
    more = len(seconds) - len(named)
    if more > 0:
        return f"{', '.join(named)} and {more} more"
    if len(named) > 1:
        return f"{', '.join(named[:-1])} and {named[-1]}"
    return "".join(named)


def rebuilt_words(rebuilt: RebuiltFrom) -> str:
    """What was done, in one clause: the reads, what differed, the mixes there were."""
    count = len(rebuilt.seconds)
    return (
        f"put together from {_plural(rebuilt.reads, 'read')}, none of which "
        f"AccurateRip matched: they differ in {_plural(count, 'second')}, "
        f"{seconds_text(rebuilt.seconds)}, and of the "
        f"{_plural(rebuilt.mixes, 'mix').replace('mixs', 'mixes')} of those seconds "
        "one alone has both AccurateRip checksums"
    )


def rebuilt_of(track: object) -> RebuiltFrom | None:
    """A track record's rebuild, or None. Never raises."""
    found = getattr(track, "rebuilt", None)
    return found if isinstance(found, RebuiltFrom) else None


def was_rebuilt(chase: object) -> bool:
    """Does a chase block (the report's ``verified_read_chase``) say so? Never raises."""
    block = chase.get("rebuild") if isinstance(chase, Mapping) else None
    return isinstance(block, Mapping) and block.get("found") is True
