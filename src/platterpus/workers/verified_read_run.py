# SPDX-License-Identifier: GPL-3.0-only
"""Run the verified-read chase for one track: single reads until AccurateRip agrees.

:mod:`platterpus.verified_read_chase` decides WHETHER a track is chased; this
runs the reads (TASKS R7). Plain functions with their collaborators handed in, so
the loop is tested without Qt or a drive and ``RipWorker`` keeps only the wiring.

**Every read goes through the worker's own pass runner** (``read_once`` is
``RipWorker._read_once_for_chase``, which calls ``_rip_once``). That is what
keeps the rules this project paid for: the argv is built and checked by the
backend's chokepoint (``-N``, ranges, ``assert_metadata_lookup_disabled``), the
child is a ``Popen`` in its own session, and ``RipWorker.cancel()`` kills it
(CLAUDE.md rule 9). It runs on the rip worker's thread, never the GUI's.

**What is kept, and when.** A read is kept only when all of these hold, and the
first such read ends the chase:

* it finished cleanly (exit 0) and was not cancelled: nothing is swapped in from
  a read that did not finish, the securing pass's rule;
* its log describes exactly the track we asked for, the securing pass's
  attribution guard;
* ``verdict.reread_supersedes`` keeps it over the album's current read for
  AccurateRip's reason, the one rule for "which read is better";
* the file copies into the album atomically (``swap_in``).

**Or the reads together make the track** (TASKS R448, ``track_rebuild``): after each
read AccurateRip did not match, the reads so far are asked whether some mix of their
seconds is one it confirms by both checksums. That mix then replaces the album's file
through the same rule and the same swap, and ends the chase.

Otherwise the album keeps the file it had and the record says why. Never raises.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from platterpus.chase_record import (
    CHASE_AFTER_SECURING_PASS,
    STOPPED_ATTEMPT_LIMIT,
    STOPPED_CANCELLED,
    STOPPED_READ_DID_NOT_START,
    STOPPED_TIME_BUDGET,
    attempt_block,
    chase_block,
)
from platterpus.report_types import (
    ChaseAttemptBlock,
    RebuildBlock,
    VerifiedReadChaseBlock,
)
from platterpus.verdict import REREAD_KEPT_FOR_ACCURATERIP, reread_supersedes
from platterpus.verified_read_chase import (
    CHASE_KEPT_REBUILT,
    CHASE_KEPT_VERIFIED,
    CHASE_NONE_VERIFIED,
    CHASE_STOPPED,
    ChaseDecision,
    chase_log_section,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SingleRead:
    """What one single read returned: as ``_rip_once`` says it, plus its exit and argv."""

    success: bool
    log_path: str
    exit_code: int | None
    argv: tuple[str, ...] = ()


class RebuildFromReads(Protocol):
    """What the loop asks of ``track_rebuild.TrackRebuild``, whose promises hold."""

    @property
    def block(self) -> RebuildBlock: ...

    def offer(self, name: str, track: object, path: Path) -> None: ...

    def build(self, folder: Path) -> object | None: ...


@dataclass(frozen=True)
class ChaseRun:
    """The chase of one track: its report block, the kept read, and its log sections."""

    block: VerifiedReadChaseBlock
    #: The kept read's parsed track record, or None when nothing was kept.
    kept_track: object | None = None
    #: One section per attempt for the kept chase log (`chase_log_section`).
    sections: list[str] = field(default_factory=list)


def _only_track(parsed: object | None, number: int) -> object | None:
    """The parsed record for ``number``, when the log describes that track alone.

    The securing pass's guard, for the same reason: a verdict attributed to the
    wrong track would copy a read over a file it does not describe.
    """
    tracks: list[object] = list(getattr(parsed, "tracks", ()) or ())
    numbers = {getattr(t, "number", None) for t in tracks}
    if numbers != {number}:
        if tracks:
            log.warning(
                "verified-read chase: a read of track %s returned a log describing "
                "track(s) %s; not keeping it",
                number,
                sorted(str(n) for n in numbers),
            )
        return None
    return tracks[0]


def _log_text(path: str) -> str:
    if not path:
        return ""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        log.warning("verified-read chase: could not read %s", path, exc_info=True)
        return ""


def run_chase(
    number: int,
    decision: ChaseDecision,
    *,
    kept: object | None,
    read_once: Callable[[int, Path], SingleRead | None],
    parse_log: Callable[[str], object | None],
    swap_in: Callable[[object, Path], bool],
    cancelled: Callable[[], bool],
    after: str = CHASE_AFTER_SECURING_PASS,
    clock: Callable[[], float] = time.monotonic,
    rebuild: RebuildFromReads | None = None,
) -> ChaseRun:
    """Read ``number`` alone, up to ``decision.attempt_limit`` times. Never raises.

    ``kept`` is the parsed record of the read the album holds now (unverified, or
    the chase would not run). ``read_once(number, folder)`` runs one read into
    ``folder`` and returns None when it could not start. Each attempt's folder is
    deleted afterwards, kept read or not: a kept read has been copied out.

    **Bounded by time as well as count** (`chase_budget.py` rule 2, TASKS R49):
    before every read after the first, the chase's elapsed time is compared with
    the decision's budget, and once it has reached it no further read starts. A
    read in progress is never stopped, so the first read always runs, as the
    fork's ``--reread-time-limit`` does between ``-Z`` reads. ``clock`` is a
    monotonic clock, injected so the rule is tested without waiting.

    ``rebuild`` has the reads made before the chase already (``begin``). They are
    asked first: when they make the track, the drive reads nothing more. None: no
    rebuild is tried.
    """
    attempts: list[ChaseAttemptBlock] = []
    sections: list[str] = []
    outcome = CHASE_NONE_VERIFIED
    stopped: str | None = STOPPED_ATTEMPT_LIMIT
    kept_track: object | None = None
    kept_attempt: int | None = None
    budget = decision.budget.time_budget_seconds if decision.budget else None
    started = clock()

    def rebuilt_into(folder: Path) -> object | None:
        """The track the reads so far make, swapped into the album; or None."""
        made = rebuild.build(folder) if rebuild is not None else None
        if (
            made is not None
            and not cancelled()
            and reread_supersedes(kept, made) == REREAD_KEPT_FOR_ACCURATERIP
            and swap_in(made, folder)
        ):
            return made
        return None

    try:
        if rebuild is not None and not cancelled():
            with tempfile.TemporaryDirectory(prefix="platterpus-rebuild-") as made_in:
                kept_track = rebuilt_into(Path(made_in))
        if kept_track is not None:
            outcome, kept_attempt, stopped = CHASE_KEPT_REBUILT, 0, None
        for attempt in range(1, decision.attempt_limit + 1):
            if kept_track is not None:
                break
            if cancelled():
                outcome, stopped = CHASE_STOPPED, STOPPED_CANCELLED
                break
            if attempt > 1 and budget is not None and clock() - started >= budget:
                # Rule 2: the budget is spent. "No read verified", with the
                # reason beside it, not "stopped": nothing went wrong.
                stopped = STOPPED_TIME_BUDGET
                break
            folder = Path(tempfile.mkdtemp(prefix="platterpus-verified-read-"))
            asked = clock()
            try:
                run = read_once(number, folder)
                if run is None:  # it could not start; the worker said why
                    outcome, stopped = CHASE_STOPPED, STOPPED_READ_DID_NOT_START
                    break
                sections.append(
                    chase_log_section(
                        number,
                        attempt,
                        run.argv,
                        run.exit_code,
                        _log_text(run.log_path),
                    )
                )
                track = _only_track(parse_log(run.log_path), number)
                keep = (
                    run.success
                    and not cancelled()
                    and track is not None
                    and reread_supersedes(kept, track) == REREAD_KEPT_FOR_ACCURATERIP
                    and swap_in(track, folder)
                )
                now = clock()
                attempts.append(
                    attempt_block(
                        attempt,
                        track,
                        run.exit_code,
                        kept=keep,
                        seconds=now - asked,
                        chase_elapsed=now - started,
                    )
                )
                if keep:
                    outcome, kept_track, kept_attempt = (
                        CHASE_KEPT_VERIFIED,
                        track,
                        attempt,
                    )
                    stopped = None
                    break
                if cancelled():
                    outcome, stopped = CHASE_STOPPED, STOPPED_CANCELLED
                    break
                if rebuild is not None and run.success and track is not None:
                    name = str(getattr(track, "filename", "") or "")
                    rebuild.offer(f"single read {attempt}", track, folder / name)
                    kept_track = rebuilt_into(folder)
                    if kept_track is not None:
                        outcome, kept_attempt, stopped = (
                            CHASE_KEPT_REBUILT,
                            attempt,
                            None,
                        )
            finally:
                shutil.rmtree(folder, ignore_errors=True)
    except Exception:  # noqa: BLE001 — a chase must never crash the rip
        log.exception("verified-read chase of track %s failed; album unchanged", number)
        if kept_track is None:
            outcome, stopped = CHASE_STOPPED, STOPPED_READ_DID_NOT_START
    block = chase_block(
        decision,
        outcome=outcome,
        attempts=attempts,
        kept_attempt=kept_attempt,
        after=after,
        elapsed=clock() - started,
        stopped_reason=stopped,
    )
    if rebuild is not None:
        block["rebuild"] = {
            **rebuild.block,
            # What was made is not always what the album holds: a stop, or a swap
            # that failed, leaves the old file, and the record says what is there.
            "found": outcome == CHASE_KEPT_REBUILT,
        }
        if rebuild.block["found"] and outcome != CHASE_KEPT_REBUILT:
            block["rebuild"]["reason"] = "it was made, and could not replace the file"
    return ChaseRun(block=block, kept_track=kept_track, sections=sections)
