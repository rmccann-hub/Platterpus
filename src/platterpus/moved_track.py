# SPDX-License-Identifier: GPL-3.0-only
"""A track the ripper may have put out of place after a bad spot (the fork's US-113).

Every cyanrip before the fork's `.43`, and upstream's too, can do this: a sector the
drive will not give, in the silence that ends one track, moves the whole of a later
track by a few milliseconds, and the log says of that track
``read with no error reported``. The library cyanrip reads through
(libcdio-paranoia) puts silence of its own where the read failed, takes the
difference for a drift of the drive's, and keeps that drift for what it reads next
(`cyanrip@2b8fdf2f:docs/KNOWN-ISSUES.md`, *One bad sector in a silence moves the music
after it*).

**What gives it away is in the log, in the two tracks' own counts.** Measured here on
2026-12-29 with our build of `.42` (`132256ae`), on five imitated discs of six tracks,
one bad sector at a time in the silences: 238 rips, 693 tracks after the bad one, 10 of
them out of place. Each of the 10 had a ``DRIFT`` count of its own, and none of the 641
without one was out of place. Of the 52 with one, 42 were right, so this is a doubt and
never a finding of a fault. In the logs of real discs we hold, no track has the pattern.
The eight rips the 10 came from were made again with every track read until its reads
agree (`-Z 2`): nothing moved, and no track after the bad one had a ``DRIFT``. That is
how the app reads a disc AccurateRip does not have, unless the second read is off.

So a track is in doubt when an earlier track of the **same run** has a ``SKIP`` (the
library gave up on a read) and the track itself has a ``DRIFT``. The run matters: the
drift lives in the running program, so a track read again by itself starts clean, and
that is also the cure the sentence offers. Whoever reads the answer drops it where a
database proves the track, as :mod:`platterpus.rip_report` does.

Pure and Qt-free; it imports nothing from the parser, which calls it. Never raises.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from platterpus.track_record_sources import fork_build_number

#: The first fork build that starts the library afresh after a skip, so that no drift
#: outlives it (`cyanrip@2b8fdf2f:src/cyanrip_main.c`, `crip_place_lost`).
CURED_FROM: Final[int] = 43

#: The issue's code in the report.
MOVED_CODE: Final[str] = "track_place_in_doubt"


def _count(track: object, name: str) -> int:
    """One of a track's own paranoia counts; 0 where it is absent or no number."""
    counts = getattr(track, "paranoia_counts", None)
    value = counts.get(name) if isinstance(counts, dict) else None
    return value if type(value) is int and value > 0 else 0


def in_doubt(tracks: Iterable[object], ripper_version: str) -> frozenset[int]:
    """The places in ``tracks`` (from 0) whose audio may be out of place.

    ``tracks`` are one run's, in the order they were ripped. A build that cannot be
    named is treated as one with the fault, since every build before `.43` has it.
    """
    build = fork_build_number(ripper_version)
    if build is not None and build >= CURED_FROM:
        return frozenset()
    found: set[int] = set()
    skipped = False
    for place, track in enumerate(tracks):
        if skipped and _count(track, "DRIFT"):
            found.add(place)
        skipped = skipped or _count(track, "SKIP") > 0
    return frozenset(found)


def finding(number: object, doubt: object, *, proven: bool) -> str | None:
    """The report's sentence about one track, or ``None`` where there is none to say.

    ``doubt`` is the track's ``place_in_doubt`` as the report holds it. ``proven`` is
    whether a database matched the whole track: then its audio is in its place.
    """
    if doubt is not True or proven:
        return None
    return (
        f"track {number}: an earlier track has a spot the drive could not read, and "
        "this cyanrip can then move a later track by a few milliseconds without "
        "counting an error. This track's own counts say it may be such a one, and no "
        "database confirms it. Ripping it again by itself settles it"
    )
