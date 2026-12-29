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
never a finding of a fault. An independent review the same day (518 later tracks more)
found one layout the rule does not see: where the later track has a bad spot of its
**own**, its counts can hold that ``SKIP`` and no ``DRIFT``, which is then in the track
before. Such a track is never called clean either: its own skip is said on every surface
(``verdict.track_has_unverified_skips``). In the logs of real discs we hold, no track has the pattern.
The eight rips the 10 came from were made again with every track read until its reads
agree (`-Z 2`): nothing moved, and no track after the bad one had a ``DRIFT``.

**What gives nothing away.** The fork then found two rarer forms in the same builds,
which leave no count and no error, and which this rule cannot see
(`cyanrip@0f99de9d:docs/KNOWN-ISSUES.md`, US-116 and US-118, cured in `.43` too): the
first sectors of a track silent after a bad spot in the track before it, in 10 of 735
imitated discs, and audio from another place after a silence beside a bad spot, on
which reads of `-Z` agreed. AccurateRip and CTDB see both; nothing else here does.

So a track is in doubt when an earlier track of the **same run** has a ``SKIP`` (the
library gave up on a read) and the track itself has a ``DRIFT``. The run matters: the
drift lives in the running program, so a track read again by itself starts clean, and
that is also the cure the sentence offers. What ends the doubt is
:mod:`platterpus.track_place`'s.

**A track you stopped has no counts of its own.** cyanrip prints no block for it, so its
skips show only in the disc's total. Where that total is more than the tracks add up to,
or the log ends before it, a stopped track counts as one with a skip.

Pure and Qt-free; it imports nothing from the parser, which calls it. Never raises.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from typing import Final

from platterpus.track_record_sources import fork_build_number

#: The first fork build that starts the library afresh after a skip, so that no drift
#: outlives it (`cyanrip@2b8fdf2f:src/cyanrip_main.c`, `crip_place_lost`).
CURED_FROM: Final[int] = 43

#: The issue's code in the report.
MOVED_CODE: Final[str] = "track_place_in_doubt"


def _of(counts: object, name: str) -> int:
    """One of the library's counts; 0 where it is absent or no number."""
    value = counts.get(name) if isinstance(counts, dict) else None
    return value if type(value) is int and value > 0 else 0


def _count(track: object, name: str) -> int:
    return _of(getattr(track, "paranoia_counts", None), name)


def in_doubt(
    tracks: Iterable[object],
    ripper_version: str,
    *,
    stopped: Collection[int] = (),
    disc_counts: object = None,
) -> frozenset[int]:
    """The places in ``tracks`` (from 0) whose audio may be out of place.

    ``tracks`` are one run's, in the order they were ripped, which is the disc's.
    ``stopped`` are the numbers of the tracks the person stopped before a whole read,
    ``disc_counts`` the counts of the whole run. A build that cannot be named is treated
    as one with the fault, since every build before `.43` has it.
    """
    build = fork_build_number(ripper_version)
    if build is not None and build >= CURED_FROM:
        return frozenset()
    ripped = list(tracks)
    # A skip no track's own counts hold can only be a stopped track's, or one of an
    # earlier pass of a track read again; no counts at all rule neither out.
    unplaced = not disc_counts or _of(disc_counts, "SKIP") > sum(
        _count(track, "SKIP") for track in ripped
    )
    first_stopped = min(stopped, default=None) if unplaced else None
    found: set[int] = set()
    skipped = False
    for place, track in enumerate(ripped):
        number = getattr(track, "number", None)
        if first_stopped is not None and type(number) is int:
            skipped = skipped or number > first_stopped
        if skipped and _count(track, "DRIFT"):
            found.add(place)
        skipped = skipped or _count(track, "SKIP") > 0
    return frozenset(found)


def finding(
    number: object, doubt: object, *, settled: bool, samples_away: object = None
) -> str | None:
    """The report's sentence about one track, or ``None`` where there is none to say.

    ``doubt`` is the track's ``place_in_doubt`` as the report holds it, ``settled``
    whether anything proves its place (``track_place.settled_by``), and
    ``samples_away`` how far CTDB has it from the disc's other tracks, where CTDB says.
    """
    if doubt is not True or settled:
        return None
    said = (
        f"track {number}: after a spot the drive cannot read, this cyanrip can move a "
        "later track by a few milliseconds without counting an error. The counts in "
        "its log say this track may be such a one"
    )
    if type(samples_away) is int and samples_away:
        return (
            f"{said}, and CTDB has its sound {samples_off(samples_away)}, so it most "
            "likely did move. Ripping it again by itself puts it right"
        )
    return (
        f"{said}, and no database confirms its place. Ripping it again by itself "
        "settles it"
    )


def samples_off(samples: int) -> str:
    """``320 samples (7.3 ms) out of line with the disc's other tracks``."""
    size = abs(samples)
    return (
        f"{size:,} sample{'' if size == 1 else 's'} ({size / 44.1:.1f} ms) out of line "
        "with the disc's other tracks"
    )


def status_clause(numbers: Collection[int]) -> str:
    """The finished rip's status line about these tracks, or ``""`` for none."""
    if not numbers:
        return ""
    many = len(numbers) > 1
    listed = ", ".join(str(n) for n in numbers)
    return (
        f" Track{'s' if many else ''} {listed} may be a few milliseconds out of place "
        "after a spot the drive could not read; rip "
        f"{'each' if many else 'it'} again by itself."
    )


def eac_status_row(numbers: Collection[int]) -> list[str]:
    """The EAC-layout log's row about these tracks, for its closing report."""
    if not numbers:
        return []
    return [
        f"Track placement     : track(s) {', '.join(str(n) for n in numbers)} may be a "
        "few milliseconds out of place after a spot the drive could not read in an "
        "earlier track, and no database confirms the place — not confirmed"
    ]
