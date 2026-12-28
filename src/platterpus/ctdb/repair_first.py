# SPDX-License-Identifier: GPL-3.0-only
"""Would a CTDB repair put these tracks right? Asked before reading them again.

**The rule** (``PLANNING.md`` KDD-55, TASKS R468). When a rip has a track whose
reads disagree and AccurateRip verifies none of them, two things can put the file
right: a repair from CTDB's recovery data, or reading the track again and again
until a read AccurateRip matches comes along. On the owner's disc of 2026-12-27
the second took 101 reads over seven rips, about 2 hours 20 minutes, and one read
came out right; the repair put the track right all seven times it was needed.
And the long way is no better as proof: the read kept is the one the database
picks out, so both ways rest on a database's word. So the repair comes first,
and the long way is kept for a track no repair covers.

**Only when both databases confirm it.** This works the repair out in memory and
measures the disc as it would be, with the repair's own steps
(``repair_disc.py``, ``repair_plan.py``, ``repair_apply.py``): CTDB's strongest
entry must come out exactly, and AccurateRip must hold the corrected track, by v1
or v2. Then the re-reads are skipped. Anything short of that, whatever the reason,
and the track is read again as before, so the safe direction is reading: a wrong
"yes" would leave a track wrong that reading might have put right, and a wrong
"no" costs only time.

**Nothing on disk changes here.** The repair itself still runs after the rip,
where it always has (``workers/ctdb_repair_worker.py``), makes every one of these
checks again on the files it writes, and keeps the original beside the result.

**Archival exact goes on reading** (:func:`why_not_repair_first`): it is for a
person who wants every sample from their own disc where the drive can give it. A
track it cannot read right is repaired afterwards, as before.

Blocking (it decodes the whole disc): never on the GUI thread. Never raises.
"""

from __future__ import annotations

import logging
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.accuraterip_db_answer import AR_MATCHED, ArDbAnswer, answer_for
from platterpus.ctdb.repair_apply import apply_fixes, prove, unchanged_reason
from platterpus.ctdb.repair_disc import (
    PcmDecoder,
    RepairStopped,
    accuraterip_witness,
    decode_track,
    rebuilt_disc,
)
from platterpus.ctdb.repair_plan import plan_repair
from platterpus.ctdb.repair_types import RepairPlan
from platterpus.ctdb.verify import CtdbVerifyResult
from platterpus.deps.registry import probe_dependency
from platterpus.report_types import RepairCheckBlock

log = logging.getLogger(__name__)

#: Why the check is not made at all, for the live log and the tests.
READS_EVERYTHING: Final[str] = (
    "this rip reads every track until its reads agree, and goes on reading for a "
    "track AccurateRip does not verify"
)
CHECK_OFF: Final[str] = "the CTDB check after a rip is off in Settings"
REPAIR_OFF: Final[str] = "the CTDB repair after a rip is off in Settings"


def why_not_repair_first(config: object) -> str | None:
    """Why this rip reads again without asking for a repair first; None: it asks.

    Read off the settings the rip starts with. A missing setting counts as off:
    the answer it gives then, reading again, is the one that changes no result.
    """
    if getattr(config, "secure_rerip_dynamic", None) is not True:
        return READS_EVERYTHING
    if getattr(config, "ctdb_verify_after_rip", None) is not True:
        return CHECK_OFF
    if getattr(config, "ctdb_repair_after_rip", None) is not True:
        return REPAIR_OFF
    return None


@dataclass(frozen=True)
class ExpectedTrack:
    """One track as the repair would leave it, and what AccurateRip says of that."""

    track: int  # the disc's own number for it
    samples: int
    copy_crc: int
    accuraterip_v1: ArDbAnswer
    accuraterip_v2: ArDbAnswer

    @property
    def confirmed(self) -> bool:
        """AccurateRip holds it, by either version: the program's one "verified"."""
        return AR_MATCHED in (self.accuraterip_v1.answer, self.accuraterip_v2.answer)


@dataclass(frozen=True)
class RepairForecast:
    """What the repair would do. ``reason`` is why there is none to expect."""

    tracks: tuple[ExpectedTrack, ...] = ()
    reason: str = ""
    entry_id: str = ""
    entry_confidence: int = 0
    seconds: float | None = None

    def track(self, number: int) -> ExpectedTrack | None:
        return next((t for t in self.tracks if t.track == number), None)

    def why_not(self, numbers: Sequence[int]) -> str | None:
        """Why ``numbers`` must still be read again, or None when none need be.

        All of them or none: a read kept for one track changes the disc, and the
        repair of another was worked out for the disc as it is now.
        """
        if self.reason:
            return self.reason
        for number in numbers:
            expected = self.track(number)
            if expected is None:
                return f"the repair would change nothing on track {number}"
            if not expected.confirmed:
                answer = expected.accuraterip_v2
                return (
                    f"AccurateRip does not confirm track {number} as the repair "
                    f"would leave it ({answer.reason or answer.answer})"
                )
        return None if numbers else "no track was asked about"


def check_block(forecast: RepairForecast, numbers: Sequence[int]) -> RepairCheckBlock:
    """``verified_read_chase.repair_check``: the forecast for the report."""
    why_not = forecast.why_not(numbers)
    return {
        "confirmed": why_not is None,
        "reason": why_not,
        "entry_id": forecast.entry_id or None,
        "entry_confidence": forecast.entry_confidence or None,
        "seconds": None if forecast.seconds is None else round(forecast.seconds, 2),
        "tracks": [
            {
                "track": t.track,
                "samples_corrected": t.samples,
                "pcm_crc32_after": f"{t.copy_crc:08X}",
                "accuraterip_v1_confidence": t.accuraterip_v1.confidence,
                "accuraterip_v2_confidence": t.accuraterip_v2.confidence,
            }
            for t in forecast.tracks
        ],
    }


def forecast_sentence(forecast: RepairForecast, numbers: Sequence[int]) -> str:
    """The live log's line about the check. Never raises."""
    named = ", ".join(str(n) for n in numbers)
    which = f"track {named}" if len(numbers) == 1 else f"tracks {named}"
    why_not = forecast.why_not(numbers)
    if why_not is not None:
        return (
            f"[verified read] {which}: a repair from CTDB would not settle it, so it "
            f"is read again: {why_not}"
        )
    return (
        f"[verified read] {which}: not read again. A repair from CTDB entry "
        f"{forecast.entry_id} ({forecast.entry_confidence:,} submissions) puts it "
        "right, and AccurateRip confirms the result; the repair runs after the rip."
    )


def forecast_repair(
    flac_paths: Sequence[Path],
    numbers: Sequence[int],
    result: CtdbVerifyResult,
    *,
    track_frames: Sequence[int],
    accuraterip_verified: Mapping[int, bool | None],
    accuraterip_lookup: Callable[[int], object | None],
    decoder: PcmDecoder,
    missing_tool: str | None = None,
) -> RepairForecast:
    """Work the repair of ``flac_paths`` out in memory, and say what it would give.

    ``numbers`` are the disc's own numbers for the files, in the same order (they
    differ from 1, 2, 3 on a disc that starts with a data track). ``result`` is
    the CTDB check of these files; ``accuraterip_lookup`` asks AccurateRip about
    the disc, given its track count, and is called only once the repair is proven.
    ``missing_tool`` is why the repair could not write a file here, when it could
    not (``FlacRewriter.missing``). Never raises.
    """
    try:
        return _forecast(
            list(flac_paths),
            tuple(numbers),
            result,
            track_frames,
            accuraterip_verified,
            accuraterip_lookup,
            decoder,
            missing_tool,
        )
    except RepairStopped as exc:
        return RepairForecast(reason=exc.reason)
    except Exception as exc:  # noqa: BLE001 — no forecast means the track is read again
        log.exception("the repair could not be worked out in advance")
        return RepairForecast(reason=f"it could not be worked out ({exc})")


def _forecast(
    paths: list[Path],
    numbers: tuple[int, ...],
    result: CtdbVerifyResult,
    track_frames: Sequence[int],
    accuraterip_verified: Mapping[int, bool | None],
    accuraterip_lookup: Callable[[int], object | None],
    decoder: PcmDecoder,
    missing_tool: str | None,
) -> RepairForecast:
    if len(numbers) != len(paths):
        raise RepairStopped("the files could not be matched to the disc's tracks")
    if missing_tool:
        raise RepairStopped(missing_tool)
    numpy = probe_dependency("numpy")
    if numpy is None or not numpy.present:
        raise RepairStopped("numpy is not installed, which the repair needs")
    plan = plan_repair(
        result.localisation,
        result.entries,
        result.disc_crcs,
        track_frames,
        accuraterip_verified=accuraterip_verified,
    )
    if not isinstance(plan, RepairPlan):
        raise RepairStopped(plan.reason)
    corrected: dict[int, bytes] = {}
    for place in plan.tracks:
        read = decode_track(decoder, paths[place - 1])
        problem = unchanged_reason(read, place, plan)
        if problem:
            raise RepairStopped(problem)
        fixed = apply_fixes(read, plan.fixes_for(place))
        if isinstance(fixed, str):
            raise RepairStopped(fixed)
        corrected[place] = fixed
    proof = prove(plan, rebuilt_disc(plan, paths, decoder, corrected))
    if isinstance(proof, str):
        raise RepairStopped(proof)
    lookup = accuraterip_lookup(len(paths))
    expected: list[ExpectedTrack] = []
    for place, pcm in corrected.items():
        v1, v2 = accuraterip_witness(pcm, place, len(paths))
        expected.append(
            ExpectedTrack(
                track=numbers[place - 1],
                samples=len(plan.fixes_for(place)),
                copy_crc=zlib.crc32(pcm) & 0xFFFFFFFF,
                accuraterip_v1=answer_for(lookup, place, v1),
                accuraterip_v2=answer_for(lookup, place, v2),
            )
        )
    return RepairForecast(
        tracks=tuple(expected),
        entry_id=plan.entry_id,
        entry_confidence=plan.confidence,
    )


__all__ = [
    "CHECK_OFF",
    "READS_EVERYTHING",
    "REPAIR_OFF",
    "ExpectedTrack",
    "RepairForecast",
    "check_block",
    "forecast_repair",
    "forecast_sentence",
    "why_not_repair_first",
]
