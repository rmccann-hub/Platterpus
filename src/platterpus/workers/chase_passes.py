# SPDX-License-Identifier: GPL-3.0-only
"""The verified-read chase over a whole pass's tracks, and where its logs are kept.

:mod:`platterpus.workers.verified_read_run` reads ONE track until AccurateRip
agrees; this runs it over the tracks a pass left unverified, and keeps every
attempt's log beside the album's. Split out in round 39 (gate G1), when the
chase learned to follow Archival Exact's ``-Z`` album pass as well as the
securing pass (``CHASE_AFTER_ALBUM_PASS``, TASKS R7's open item) and one rip
could therefore chase twice, so the loop over a pass's tracks and the loop over
one track's reads each stay a focused module.

**Composes with the ripper's own reads.** The chase runs only for a track whose
kept read AccurateRip did not verify, so it is always the FALLBACK after the
ripper's reads: today after ``-Z`` (and ``--prefer-accuraterip-match`` on
``.27`` on), and after ``.31``'s ``--reread-until-accuraterip CONF``, which
every ``-Z`` pass sends to a build that lists it (their round 38 lap 16 S13;
their round 39 lap 3 S15 for the album pass), whose reads would already have
kept a verified read where the drive gave one. A track that option left
verified is not chased; one it could not verify is, under the same budget.

**A repair is asked about first** (``PLANNING.md`` KDD-55, TASKS R468), when the
rip hands in ``repair_check``. Before any track is read again, CTDB is asked what
its repair of the album as it stands would give. The tracks it would put right,
AccurateRip confirming each, are not read again; the repair runs after the rip.
The others are read again first, since a read that is kept changes the album, and
the question is then asked anew.

Plain functions with their collaborators handed in, run on the rip worker's
thread, never the GUI's. Never raises.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from platterpus.accuraterip_standing import (
    AR_STANDING_IN_DATABASE,
    accuraterip_standing,
)
from platterpus.chase_record import (
    CHASE_AFTER_ALBUM_PASS,
    CHASE_AFTER_SECURING_PASS,
    skipped_block,
)
from platterpus.chase_words import chase_sentence
from platterpus.ctdb.repair_first import (
    RepairForecast,
    check_block,
    forecast_sentence,
)
from platterpus.read_speed_ladder import tracks_failing_accuraterip
from platterpus.report_types import RetriedTrackBlock
from platterpus.securing_pass import TRIGGER_ACCURATERIP
from platterpus.verdict import REREAD_KEPT_FOR_ACCURATERIP
from platterpus.verified_read_chase import (
    CHASE_SKIPPED_REPAIR_CONFIRMED,
    ChaseDecision,
    chase_log_path_for,
    plan_chase,
    securing_pass_read_checksums,
)
from platterpus.workers.verified_read_run import (
    RebuildFromReads,
    SingleRead,
    run_chase,
)

log = logging.getLogger(__name__)

#: What a CTDB repair of the album would give: told which reads replaced the album
#: pass's so far, and what to call as it works (``RepairFirstCheck.forecast``).
RepairCheck = Callable[[Mapping[int, object], Callable[[], None]], RepairForecast]

#: A track's rebuild from its reads, given the read the album holds; None when it
#: cannot be tried and there is nothing to say of it (``track_rebuild``).
RebuildFor = Callable[[int, object | None], RebuildFromReads | None]


@dataclass(frozen=True)
class _Waiting:
    """One track the decision says to read again, and the read the album holds."""

    entry: RetriedTrackBlock
    decision: ChaseDecision
    kept: object | None

    @property
    def number(self) -> int:
        return self.entry["track"]


def _next_to_read(waiting: list[_Waiting], forecast: RepairForecast | None) -> int:
    """The place of the first track no repair would settle; -1 when there is none."""
    if forecast is None:
        return 0
    for place, item in enumerate(waiting):
        if forecast.why_not([item.number]) is not None:
            return place
    return -1


def _checking(numbers: list[int]) -> str:
    named = ", ".join(str(n) for n in numbers)
    which = f"track {named}" if len(numbers) == 1 else f"tracks {named}"
    return (
        f"Asking CTDB whether a repair would put {which} right, before reading again…"
    )


def _ask(
    check: RepairCheck,
    kept: Mapping[int, object],
    numbers: list[int],
    status: Callable[[str], None],
) -> RepairForecast:
    """Ask, saying so now and again as each file is read. Never raises.

    The caller's own guard would end every track's reads with the question's
    failure; here a question that fails means the tracks are read again.
    """
    asking = partial(status, _checking(numbers))
    asking()
    try:
        return check(kept, asking)
    except Exception as exc:  # noqa: BLE001 — no answer means the tracks are read again
        log.exception("asking CTDB for a repair first failed")
        return RepairForecast(reason=f"the check failed ({exc})")


def chase_tracks(
    entries: list[RetriedTrackBlock],
    *,
    rerip_log: object,
    rerip_log_text: str,
    first_pass_tracks: dict[int, object],
    shipped: dict[int, object],
    max_retries: int,
    read_once: Callable[[int, Path], SingleRead | None],
    parse_log: Callable[[str], object | None],
    swap_in: Callable[[object, Path], bool],
    cancelled: Callable[[], bool],
    say: Callable[[str], None],
    status: Callable[[str], None],
    clock: Callable[[], float] = time.monotonic,
    after: str = CHASE_AFTER_SECURING_PASS,
    repair_check: RepairCheck | None = None,
    rebuild_for: RebuildFor | None = None,
) -> tuple[dict[int, object], list[str]]:
    """Chase each track the securing pass (or the album pass) just recorded.

    ``entries`` are ``retried_tracks`` records; each one the chase applied to
    gets a ``verified_read_chase`` block, and a kept read sets ``replaced`` and
    ``replaced_because``. ``shipped`` is the worker's records of reads already
    swapped in, so the read the album keeps now is known. Returns the kept
    reads' parsed records by track, and every attempt's log section. Never
    raises.

    ``after`` says which pass ``rerip_log`` is. After a securing pass it is that
    pass, and ``first_pass_tracks`` the album pass. After Archival Exact's
    ``-Z`` album pass (:data:`CHASE_AFTER_ALBUM_PASS`, round 39) it is the album
    pass itself, and so is ``first_pass_tracks``: the album's read is the one
    kept, its ``-Z`` loop gives the values compared, and its block CRC is not
    compared with itself, which would read one read as two that agreed.

    ``repair_check`` is None for a rip that reads again without asking (Archival
    exact, or a setting off: ``repair_first.why_not_repair_first``).

    ``rebuild_for`` gives a track's rebuild from its reads (TASKS R448), the reads
    already made taken in; None tries none.
    """
    kept_reads: dict[int, object] = {}
    sections: list[str] = []
    waiting: list[_Waiting] = []
    try:
        # The securing pass's own lookup: the newest answer for this disc.
        in_db = accuraterip_standing(rerip_log) == AR_STANDING_IN_DATABASE
        loop = securing_pass_read_checksums(rerip_log_text)
        securing = {
            getattr(t, "number", None): t
            for t in getattr(rerip_log, "tracks", ()) or ()
        }
        for entry in entries:
            if cancelled():
                break
            number = entry["track"]
            album = first_pass_tracks.get(number)
            kept = shipped.get(number) if entry["replaced"] else None
            kept = kept if kept is not None else album
            decision = plan_chase(
                disc_in_accuraterip=in_db,
                kept=kept,
                first_pass=None if after == CHASE_AFTER_ALBUM_PASS else album,
                securing=securing.get(number),
                loop_values=loop.get(number, ()),
                max_retries=max_retries,
                album_pass=album,
            )
            if decision is None:
                continue
            if not decision.run:
                entry["verified_read_chase"] = skipped_block(decision, after)
                continue
            waiting.append(_Waiting(entry, decision, kept))
        forecast: RepairForecast | None = None
        while waiting and not cancelled():
            if repair_check is not None and forecast is None:
                forecast = _ask(
                    repair_check,
                    {**shipped, **kept_reads},
                    [item.number for item in waiting],
                    status,
                )
                if cancelled():
                    break
            place = _next_to_read(waiting, forecast)
            if forecast is not None and place < 0:
                numbers = [item.number for item in waiting]
                for item in waiting:
                    block = skipped_block(
                        item.decision, after, outcome=CHASE_SKIPPED_REPAIR_CONFIRMED
                    )
                    block["repair_check"] = check_block(forecast, numbers)
                    item.entry["verified_read_chase"] = block
                say(forecast_sentence(forecast, numbers))
                break
            item = waiting.pop(place)
            number = item.number
            if forecast is not None:
                say(forecast_sentence(forecast, [number]))
            status(
                f"Reading track {number} again, singly, for a read AccurateRip "
                "verifies…"
            )
            run = run_chase(
                number,
                item.decision,
                kept=item.kept,
                read_once=read_once,
                parse_log=parse_log,
                swap_in=swap_in,
                cancelled=cancelled,
                after=after,
                clock=clock,
                rebuild=rebuild_for(number, item.kept) if rebuild_for else None,
            )
            if forecast is not None:
                run.block["repair_check"] = check_block(forecast, [number])
            item.entry["verified_read_chase"] = run.block
            sections.extend(run.sections)
            say(chase_sentence(number, run.block))
            if run.kept_track is not None:
                item.entry["replaced"] = True
                item.entry["replaced_because"] = REREAD_KEPT_FOR_ACCURATERIP
                kept_reads[number] = run.kept_track
                forecast = None  # the album has changed, so what a repair gives has
    except Exception:  # noqa: BLE001 — the chase must never crash the rip
        log.exception("verified-read chase failed; album unchanged from here")
    return kept_reads, sections


def album_pass_entries(album_log: object, handled: set[int]) -> list[RetriedTrackBlock]:
    """Records for the chase after Archival Exact's ``-Z`` album pass (round 39).

    One per track AccurateRip did not verify (``tracks_failing_accuraterip``,
    the predicate the dynamic securing pass picks its tracks by, data tracks
    and one-frame matches handled alike) that no securing pass has recorded:
    ``handled`` holds those, which the chase after that pass already
    considered. ``reripped_z`` is 0 and ``converged`` False because no ``-Z``
    re-read ran for these tracks; the chase's own block says what did. Never
    raises.
    """
    try:
        failing = tracks_failing_accuraterip(album_log, include_offset_variant=True)
    except Exception:  # noqa: BLE001 — no list means no chase, never a crash
        log.exception("could not list the album pass's unverified tracks")
        return []
    return [
        {
            "track": number,
            "trigger": TRIGGER_ACCURATERIP,
            "reripped_z": 0,
            "converged": False,
            "replaced": False,
            "replaced_because": None,
        }
        for number in failing
        if number not in handled
    ]


def keep_chase_logs(
    album_log_path: str, sections: list[str], *, append: bool = False
) -> Path | None:
    """Write every attempt's log beside the album's; the path, or None. Never raises.

    ``append`` adds to what this rip already wrote there: Archival Exact can
    chase twice in one rip (after its securing pass, then after its album pass),
    and the second must not erase the first's logs.
    """
    if not sections or not album_log_path:
        return None
    target = chase_log_path_for(album_log_path)
    try:
        with target.open("a" if append else "w", encoding="utf-8") as handle:
            handle.write("".join(sections))
    except OSError:
        log.exception("could not keep the verified-read chase's logs")
        return None
    return target
