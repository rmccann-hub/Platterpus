# SPDX-License-Identifier: GPL-3.0-only
"""Offer the existing CTDB repair on an old rip, into a NEW folder (TASKS R204).

The repair itself is the one the app runs after a rip (``ctdb/repair.py``,
through its one caller ``ctdb/repair_run.repair_verified_rip``): plan toward the
strongest CTDB entry, prove the corrected audio against the entry before
anything is replaced, and refuse every case it cannot prove. Nothing about it is
copied or changed here. What differs is WHERE it works:

1. The rip's FLACs are **copied** into a new folder (``shift.destination_problem``
   checked first; ``exist_ok=False``), and the repair runs on the copies, so the
   originals are never written to. The repair replaces a file by renaming a
   proved candidate over it and keeps what it replaced as
   ``<name>.before-ctdb-repair``; in the new folder that kept file is the copy of
   an original that still sits untouched in the rip's folder, so it is removed.
2. **AccurateRip's per-track answer** is the check's own, measured on these
   files (a track it verified is never rewritten: the repair plan's guard),
   instead of the rip log's that the app's repair reads.
3. **After a repair**, CTDB is asked again about the repaired copies
   (``after_repair``), and AccurateRip's answer for each repaired track's new
   checksums is put on the record (``ctdb/repair_accuraterip.with_accuraterip``).
4. When the repair refuses or fails, the new folder is removed: copies identical
   to the originals would only look like a result.

Blocking; the worker's thread only. Never raises.
"""

from __future__ import annotations

import dataclasses
import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from platterpus.accuraterip_db_answer import AR_MATCHED
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.adapters.flac_rewrite import FlacRewriter
from platterpus.ctdb.repair_accuraterip import with_accuraterip
from platterpus.ctdb.repair_commit import backup_path
from platterpus.ctdb.repair_disc import PcmDecoder
from platterpus.ctdb.repair_run import repair_verified_rip
from platterpus.ctdb.repair_types import RepairStatus, failed
from platterpus.ctdb.toc import SamplesProbe
from platterpus.ctdb.verify import CtdbVerifyResult, verify_rip
from platterpus.old_rip.check import OldRipCheck
from platterpus.old_rip.judge import WRONG

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RepairCopyOutcome:
    """The repair's verify result (``repair`` and ``after_repair`` set), and where."""

    destination: Path
    result: CtdbVerifyResult | None
    kept: bool
    reason: str = ""
    cancelled: bool = False


def accuraterip_answers(check: OldRipCheck) -> dict[int, bool | None]:
    """Per track: True where AccurateRip verified it, False where it says wrong."""
    answers: dict[int, bool | None] = {}
    for judgement in check.tracks:
        if AR_MATCHED in (judgement.ar_v1.answer, judgement.ar_v2.answer):
            answers[judgement.track] = True
        elif judgement.verdict == WRONG and judgement.by == "AccurateRip":
            answers[judgement.track] = False
        else:
            answers[judgement.track] = None
    return answers


def repair_into(
    check: OldRipCheck,
    destination: Path,
    *,
    client: CTDBClient,
    decoder: PcmDecoder,
    probe: SamplesProbe,
    rewriter: FlacRewriter,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, int, str], None] = lambda _d, _t, _w: None,
) -> RepairCopyOutcome:
    """Copy the rip to ``destination`` and repair the copies; keep them only if repaired."""
    plan, ctdb = check.plan, check.ctdb
    if plan is None or ctdb is None or not check.can_repair:
        return RepairCopyOutcome(
            destination, None, False, "there is nothing CTDB can repair"
        )
    try:
        destination.mkdir(exist_ok=False)
    except OSError as exc:
        return RepairCopyOutcome(
            destination, None, False, f"could not make {destination}: {exc}"
        )
    copies: list[Path] = []
    try:
        for index, name in enumerate(plan.files):
            if cancelled():
                raise InterruptedError
            progress(index, len(plan.files) + 2, f"Copying {name}")
            target = destination / name
            shutil.copy2(plan.folder / name, target)
            copies.append(target)
    except (OSError, InterruptedError) as exc:
        shutil.rmtree(destination, ignore_errors=True)
        stopped = isinstance(exc, InterruptedError)
        return RepairCopyOutcome(
            destination,
            None,
            False,
            "cancelled" if stopped else f"could not copy the files: {exc}",
            cancelled=stopped,
        )
    progress(len(plan.files), len(plan.files) + 2, "Repairing the copies")
    repaired = repair_verified_rip(
        copies,
        ctdb,
        accuraterip_verified=accuraterip_answers(check),
        samples_probe=probe,
        decoder=decoder,
        rewriter=rewriter,
    )
    record = repaired.repair or failed("the repair returned no record")
    if record.status is not RepairStatus.REPAIRED or cancelled():
        shutil.rmtree(destination, ignore_errors=True)
        why = "cancelled" if cancelled() else record.reason
        return RepairCopyOutcome(
            destination, repaired, False, why, cancelled=cancelled()
        )
    for copy in copies:
        backup_path(copy).unlink(missing_ok=True)  # the original is in the rip's folder
    progress(
        len(plan.files) + 1,
        len(plan.files) + 2,
        "Checking the repaired copies against CTDB",
    )
    after = verify_rip(copies, client, decoder=decoder, samples_probe=probe)
    result = dataclasses.replace(
        repaired,
        repair=with_accuraterip(record, check.accuraterip),
        after_repair=after,
    )
    log.info("CTDB repair kept in %s", destination)
    return RepairCopyOutcome(destination, result, True)
