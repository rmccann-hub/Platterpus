# SPDX-License-Identifier: GPL-3.0-only
"""The ``-Z`` passes' time limit: rule 2 of the chase budget, where cyanrip carries it.

:mod:`platterpus.chase_budget` states rule 2 (TASKS R49, round 39): a track's
re-reads may take the larger of 5 x its length and 2 x its album-pass read time.
The verified-read chase checks it itself, between single reads. The securing
pass reads with ``-Z``, so there the fork's own ``--reread-time-limit`` (``.28``
on) can carry it, checked between whole-track reads inside one cyanrip run; this
module turns the pass's tracks into that one number. The flag's words, range and
gate are ``adapters/reread_time_limit_args.py``.

**The album pass too, from 2026-12-16** (the owner's *"Same limit on the album
pass (Recommended)"*): Archival Exact's album pass reads every track with ``-Z``,
and until then only the count bounded those reads, which is how the damaged
disc's track 18 took 11 h 39 min over five reads on 2026-12-14 (TASKS R49). It
gets the same rule from :func:`album_pass_time_limit`. Its second term, 2 x the
album pass's own read time, does not exist before that pass has read, so there
the rule is its first term alone: 5 x the track's length, from the disc's own
table of contents (:func:`toc_track_seconds`).

Pure, no Qt, no I/O; never raises.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping, Sequence

from platterpus.adapters.reread_time_limit_args import REREAD_TIME_LIMIT_MAX_SECONDS
from platterpus.chase_budget import (
    SECTORS_PER_SECOND,
    read_elapsed_seconds,
    time_budget_seconds,
    track_seconds,
)

log = logging.getLogger(__name__)


def securing_pass_time_limit(
    tracks: Sequence[int], album_tracks: Mapping[int, object]
) -> int | None:
    """Rule 2 for the securing pass's ``-Z`` reads, in cyanrip's whole seconds.

    Where it fits: the securing pass reads with ``-Z``, so the fork's
    ``--reread-time-limit`` carries rule 2 there (``.28`` on; the backend sends
    it only to a build whose contract lists it). The option is one value for the
    whole run, so it is the LARGEST of the pass's tracks' budgets: no track is cut
    below its own. ``None`` when any track's budget cannot be computed (no stated
    length): the count alone then bounds the pass, as before round 39, rather
    than a limit taken from another track. ``album_tracks`` is the album pass's
    record per track. Rounded up to a whole second and kept within the option's
    range (1 to INT32_MAX). Never raises.
    """
    try:
        budgets: list[float] = []
        for number in tracks:
            album = album_tracks.get(number)
            budget = time_budget_seconds(
                track_seconds(album), read_elapsed_seconds(album)
            )
            if budget is None:
                return None
            budgets.append(budget)
        if not budgets:
            return None
        return max(1, min(math.ceil(max(budgets)), REREAD_TIME_LIMIT_MAX_SECONDS))
    except Exception:  # noqa: BLE001 — no limit is the behaviour before round 39
        log.exception("securing pass time limit failed; sending none")
        return None


def toc_track_seconds(offsets: Sequence[int], lead_out: int) -> tuple[float, ...]:
    """Each track's length in seconds from a table of contents, in track order.

    ``offsets`` are the tracks' start sectors and ``lead_out`` the sector after the
    last, as the scan's TOC gives them (``submit_url_toc``); a track's length is
    the next start minus its own, over 75 sectors a second. ``()`` for a TOC that
    is not increasing or not whole numbers, so a damaged TOC asks for no limit
    rather than a wrong one. Never raises.
    """
    try:
        starts = [*offsets, lead_out]
        if len(starts) < 2 or any(
            isinstance(n, bool) or not isinstance(n, int) for n in starts
        ):
            return ()
        lengths = [b - a for a, b in zip(starts, starts[1:], strict=False)]
        if any(sectors <= 0 for sectors in lengths):
            return ()
        return tuple(sectors / SECTORS_PER_SECOND for sectors in lengths)
    except TypeError:  # an offsets argument that is not a sequence at all
        return ()


def album_pass_time_limit(
    tracks: Sequence[int], track_seconds: Sequence[float]
) -> int | None:
    """Rule 2 for the album pass's ``-Z`` reads, in cyanrip's whole seconds.

    ``tracks`` are the track numbers the pass reads (every track for a whole-disc
    rip) and ``track_seconds`` the disc's lengths by track number minus one
    (:func:`toc_track_seconds`). Like the securing pass's, one value for the run,
    the LARGEST of the tracks' budgets, so no track is cut below its own; and
    ``None`` when a track's length is not known, so the count alone bounds the pass,
    as before 2026-12-16. The budget is 5 x the length: the read-time term needs a
    read this pass has not made yet (the module docstring). Never raises.
    """
    try:
        budgets: list[float] = []
        for number in tracks:
            if isinstance(number, bool) or not 1 <= number <= len(track_seconds):
                return None
            budget = time_budget_seconds(track_seconds[number - 1], None)
            if budget is None:
                return None
            budgets.append(budget)
        if not budgets:
            return None
        return max(1, min(math.ceil(max(budgets)), REREAD_TIME_LIMIT_MAX_SECONDS))
    except Exception:  # noqa: BLE001 — no limit is the behaviour before 2026-12-16
        log.exception("album pass time limit failed; sending none")
        return None
