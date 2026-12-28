# SPDX-License-Identifier: GPL-3.0-only
"""The verified-read chase: whether a track gets extra single reads, and the record.

**What it is for** (TASKS R7). On the 2026-10-12 hardware run the securing pass
read track 5 of the reference disc as ``C96464AB`` once, the one value AccurateRip
verifies (v2 confidence 200), and then twice as ``4065BECC``. At the repeat limit
cyanrip keeps the majority read, so the verified read was thrown away. Over 26
committed rips of that disc, tracks 3 and 5 often settle on values AccurateRip
rejects (``docs/eac-parity.md`` Part E §E2). Majority of reads is our drive
agreeing with itself; an AccurateRip match is other people's discs agreeing with
ours. When the two disagree, AccurateRip is the stronger evidence
(``verdict.reread_supersedes`` already says so for the securing pass's read).

**What the chase does.** After the securing pass, a track whose kept read
AccurateRip did not verify is read again ALONE, one read at a time with no
``-Z``, up to a bounded number of attempts, and the first read AccurateRip
verifies is kept. If none does, nothing changes and the record says so. We do
not control cyanrip's ``-Z`` and do not change the fork; every read is an
ordinary ``-l N`` rip through the same backend and argv chokepoint as any other.

**Why each read is judged by its own AccurateRip result, not by its CRC.** The
first idea was "re-read until the CRC equals the verified one". Within one
securing pass we cannot know which read was the verified one: cyanrip computes
the AccurateRip checksums only for the read it keeps, and the per-read values it
prints are the complement of the EAC CRC32 on builds before ``9669d84``. A single
read, on the other hand, is the read cyanrip keeps, so its own log carries its own
AccurateRip v1/v2 result. Each kept file then carries its own proof, in its own
log, and nothing depends on a CRC remembered from another read.

**When it runs** (:func:`plan_chase`), all three must hold:

* **the disc is in AccurateRip**, by the securing pass's own lookup. Otherwise no
  read can be verified, so extra reads only cost time;
* **the read the album keeps is not verified** (:func:`~platterpus.parsers.
  rip_log.track_accuraterip_verified`, confidence >= 1). See *the threshold*;
* **the drive returned more than one value for the track**: two different values
  among the securing pass's printed reads, or a securing-pass CRC unlike the album
  pass's. A drive that returned one value every time is reading a pressing
  AccurateRip does not hold, or a fault it reproduces; another read of that is not
  likely to differ, and on a disc whose every track fails that way a chase would
  cost several whole-disc reads for nothing. The 2026-10-12 track 5 (``C96464AB``
  once, ``4065BECC`` twice) and round 32's (``C96464AB`` once, ``E0036697`` three
  times, ``round32fullwholediscsecuringpass.txt``) both pass this test.

**And only when no repair would do** (KDD-55, 2026-12-28): a track that passes all
three is first asked of :mod:`platterpus.ctdb.repair_first`, except under Archival
exact, and is not chased when both databases confirm the repair.

**The threshold: confidence >= 1, the program's one definition of verified.**
The brief offered ``>= 2``. We keep ``>= 1`` because three surfaces must agree:
``reread_supersedes`` already keeps a securing-pass read over a converged one at
``>= 1``, the verdict and the report call a track verified at ``>= 1``, and the
chase keeps a read only when ``reread_supersedes`` says so. A stricter bar here
alone would refuse reads the report then calls verified (two keys for one
question). Confidence counts how many other submitters share the checksum; it is
not a measure of how exact the match is, and a chance 32-bit match is about one in
four billion. The confidence of every attempt is recorded, so a reader can apply
a stricter bar to the record.

**The bound** (round 39, :mod:`platterpus.chase_budget`, rules 1 to 3). For a
track AccurateRip knows weakly or not at all it is the user's ``-r``, at most
:data:`CHASE_ATTEMPTS_CEILING`: cyanrip describes ``-r`` as the limit "per frame,
and per whole-track re-read", the user's answer to how many whole-track reads of
one track they accept. For a track AccurateRip's top entry holds at confidence 10
or more, the limit is 16, and TIME bounds the chase: the larger of 5 x the track's
length and 2 x its album-pass read time, checked between reads. A read that one
in three reads gets right needs more than five tries to be reached on five rips in
a row; ``chase_budget.py`` has the arithmetic and the measurements behind it.

Pure: no Qt, no I/O, never raises. The attempts themselves are run by
:mod:`platterpus.workers.verified_read_run`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

# `CHASE_ATTEMPTS_CEILING` (5) moved to `chase_budget` in round 39, beside the
# limits that now sit over it; re-exported here, its home before, by name.
from platterpus import sibling_names
from platterpus.chase_budget import CHASE_ATTEMPTS_CEILING as CHASE_ATTEMPTS_CEILING
from platterpus.chase_budget import ChaseBudget, plan_budget
from platterpus.chase_record import track_crc
from platterpus.parsers.cyanrip_log import (
    finished_track,
    secure_rerip_read_checksum,
)
from platterpus.parsers.rip_log import track_accuraterip_verified
from platterpus.report_types import RetriedTrackBlock, VerifiedReadChaseBlock

log = logging.getLogger(__name__)

#: ``verified_read_chase.outcome``: a read AccurateRip verifies was kept.
CHASE_KEPT_VERIFIED: Final[str] = "kept_verified_read"
#: No read matched whole, and the reads together made the track AccurateRip confirms
#: (TASKS R448, ``workers/track_rebuild.py``).
CHASE_KEPT_REBUILT: Final[str] = "kept_rebuilt_track"
#: No attempt was verified; the album keeps what it had. ``stopped_reason`` says
#: whether the attempt limit or (from schema 45) the time budget ended it.
CHASE_NONE_VERIFIED: Final[str] = "no_read_verified"
#: Cancelled, or a read failed to start; the album keeps what it had.
CHASE_STOPPED: Final[str] = "stopped"
#: Not attempted: the drive returned one value every time.
CHASE_SKIPPED_READS_AGREED: Final[str] = "skipped_reads_agreed"
#: Not attempted: no two values could be compared (tri-state: not "agreed").
CHASE_SKIPPED_NOT_DETERMINED: Final[str] = "skipped_reads_not_determined"
#: Not attempted: a CTDB repair puts the track right and AccurateRip confirms the
#: result (`ctdb/repair_first.py`, KDD-55). The repair itself runs after the rip.
CHASE_SKIPPED_REPAIR_CONFIRMED: Final[str] = "skipped_repair_confirmed"

#: ``retried_tracks[].kept_read``: which read the album keeps.
KEPT_FIRST_READ: Final[str] = "first_read"
KEPT_SECURING_PASS: Final[str] = "securing_pass"
KEPT_VERIFIED_REREAD: Final[str] = "verified_reread"

#: Each chase read's own ripper log, kept beside the album's. ``.txt``, never
#: ``.log``, for the reason the securing pass's log is (`rip_addendum.
#: SECURING_PASS_LOG_SUFFIX`): the album's log is found by its suffix.
#: Defined in `sibling_names`, so the name-length check leaves room for it (R88).
CHASE_LOG_SUFFIX: Final[str] = sibling_names.CHASE_LOG_SUFFIX
#: How each read's section of that log begins (`chase_log_tally` counts them, R375).
CHASE_SECTION_MARK: Final[str] = "=== Platterpus verified-read chase: "

#: The most read values kept per track; a ``-Z`` loop is bounded by ``-r``, so
#: this is never reached on a real log, and only stops a malformed one growing.
_MAX_READS_PER_TRACK: Final[int] = 64


@dataclass(frozen=True)
class ChaseDecision:
    """Whether to chase one track. ``run`` False with an ``outcome`` is a skip.

    ``budget`` is how far the chase may go (`chase_budget.plan_budget`); its
    ``attempt_limit`` is the one copied into ``attempt_limit`` here, so the two
    cannot disagree. A decision built without one has no time budget.
    """

    run: bool
    attempt_limit: int
    distinct_reads_seen: int | None
    outcome: str = ""
    budget: ChaseBudget | None = None


def securing_pass_read_checksums(log_text: str) -> dict[int, tuple[str, ...]]:
    """Each track's ``-Z`` read values, in order, from the securing pass's log.

    The loop's lines come before the ``Track N read …`` line that ends the
    track's reads (``cyanrip_log.finished_track``, the parser's own pattern), so
    the values seen since the last such line belong to the track it names.
    Compare these only with each other (see
    :func:`~platterpus.parsers.cyanrip_log.secure_rerip_read_checksum`). Never
    raises: a log it cannot read gives ``{}``.
    """
    found: dict[int, tuple[str, ...]] = {}
    try:
        pending: list[str] = []
        for line in (log_text or "").splitlines():
            value = secure_rerip_read_checksum(line)
            if value is not None:
                if len(pending) < _MAX_READS_PER_TRACK:
                    pending.append(value)
                continue
            done = finished_track(line)
            if done is not None:
                if pending:
                    found[done[0]] = tuple(pending)
                pending = []
    except Exception:  # noqa: BLE001 — a missing hint costs a chase, never the rip
        log.exception("could not read the securing pass's per-read values")
    return found


def plan_chase(
    *,
    disc_in_accuraterip: bool,
    kept: object | None,
    first_pass: object | None,
    securing: object | None,
    loop_values: tuple[str, ...],
    max_retries: int,
    album_pass: object | None = None,
) -> ChaseDecision | None:
    """Whether to chase one track; ``None`` when the chase does not apply.

    ``kept`` is the parsed record of the read the album now keeps (the securing
    pass's when it was swapped in, else the album pass's); ``first_pass`` and
    ``securing`` are the two records whose block CRCs are compared, and
    ``loop_values`` the ``-Z`` loop's printed values (see
    :func:`securing_pass_read_checksums`). ``album_pass`` is the album pass's
    record for the budget's read time, ``first_pass`` when not given: on the
    archival path ``first_pass`` is withheld from the CRC comparison (it is the
    same read as ``securing`` there) while its read time still counts.
    ``None`` means not applicable (no read can be verified, or the kept one
    already is); a decision with ``run`` False is a skip worth recording. Never
    raises.
    """
    try:
        if not disc_in_accuraterip or kept is None:
            return None
        if track_accuraterip_verified(kept):
            return None
        budget = plan_budget(
            kept=kept,
            album_pass=album_pass if album_pass is not None else first_pass,
            max_retries=max_retries,
        )
        limit = budget.attempt_limit
        # Two kinds of evidence, never mixed: loop values only with each other,
        # block CRCs only with each other (both are EAC CRC32 on every build).
        first, second = track_crc(first_pass), track_crc(securing)
        distinct = len(set(loop_values)) if loop_values else None
        # The loop prints no value for its LAST read, so five reads showed four
        # (plan of record, Appendix I §2, defect 5). The limit-hit line can still
        # prove the count: N reads of which at most M agreed hold at least
        # ceil(N / M) values, which is all N when no two agreed.
        agreed = getattr(securing, "secure_rerip_agreement", None)
        reads = getattr(securing, "rip_count", None)
        most = getattr(agreed, "most_reads_agreed", 0)
        if getattr(agreed, "exact", False) and isinstance(reads, int) and most >= 1:
            distinct = max(distinct or 0, -(-reads // most))
        if first and second:
            if first != second:
                # Two values at least; the two sets cannot be merged into one count.
                distinct = max(distinct or 0, 2)
            elif distinct is None:
                distinct = 1  # two reads, one value
        if distinct is None:
            return ChaseDecision(
                False, limit, None, CHASE_SKIPPED_NOT_DETERMINED, budget
            )
        if distinct < 2:
            return ChaseDecision(
                False, limit, distinct, CHASE_SKIPPED_READS_AGREED, budget
            )
        return ChaseDecision(True, limit, distinct, budget=budget)
    except Exception:  # noqa: BLE001 — a plan that cannot be made changes nothing
        log.exception("plan_chase failed; not chasing this track")
        return None


def kept_read(entry: RetriedTrackBlock) -> str:
    """Which read the album keeps for one retried track (``KEPT_*``). Never raises.

    Derived, not stored, so the worker's record and the report cannot disagree:
    a chase that kept an attempt wins, then a swapped-in securing-pass read, and
    otherwise the album pass's read stayed.
    """
    chase = entry.get("verified_read_chase")
    if isinstance(chase, dict) and chase.get("kept_attempt") is not None:
        return KEPT_VERIFIED_REREAD
    if entry.get("replaced"):
        return KEPT_SECURING_PASS
    return KEPT_FIRST_READ


def copy_chase_block(
    block: VerifiedReadChaseBlock | None,
) -> VerifiedReadChaseBlock | None:
    """A copy of a chase block for the report, so it never aliases the worker's.

    Every key the block has is copied, schema 45's optional ones included, and
    a record from before them keeps exactly its own keys (`TypedDict.copy`).
    """
    if not isinstance(block, dict):
        return None
    copied = block.copy()
    copied["attempts"] = [attempt.copy() for attempt in block["attempts"]]
    if "repair_check" in block:
        check = block["repair_check"].copy()
        check["tracks"] = [track.copy() for track in check["tracks"]]
        copied["repair_check"] = check
    if "rebuild" in block:
        rebuild = block["rebuild"].copy()
        rebuild["left_out"] = list(rebuild["left_out"])
        rebuild["seconds"] = [
            {**second, "reads": list(second["reads"])} for second in rebuild["seconds"]
        ]
        copied["rebuild"] = rebuild
    return copied


def chase_log_path_for(log_path: str | Path) -> Path:
    """``…/Album.log`` → ``…/Album.platterpus-verified-read.txt``."""
    path = Path(log_path)
    return path.with_name(sibling_names.chase_log_name(path.name))


def chase_log_section(
    number: int,
    attempt: int,
    argv: tuple[str, ...],
    exit_code: int | None,
    text: str,
    *,
    homes: Sequence[str] | None = None,
) -> str:
    """One attempt's section of the kept chase log: what ran, how it ended, its log.

    The argv as spawned (home folder as ``~``, by the export's own
    `export_redaction.redact_text`, since run C of 2026-10-22 wrote the absolute
    path five times per record) and the exit status head the ripper's own log,
    which is signed and copied whole, as written. ``homes`` is for tests.
    """
    from platterpus.export_redaction import redact_text, this_machines_homes

    status = "never reaped" if exit_code is None else str(exit_code)
    argv_line = "argv: " + " ".join(argv) if argv else "argv: (not recorded)"
    known = this_machines_homes() if homes is None else list(homes)
    head = [
        f"{CHASE_SECTION_MARK}track {number}, attempt {attempt} ===",
        redact_text(argv_line, homes=known)[0],
        f"exit status: {status}",
        "",
    ]
    return "\n".join(head) + (text or "(the read wrote no log)\n").rstrip("\n") + "\n\n"
