# SPDX-License-Identifier: GPL-3.0-only
"""Decide what an old rip's checksums say, per track and for the whole disc (R204).

Pure decisions over numbers already measured (``old_rip/check.py`` measures
them): no I/O, no Qt, never raises. Kept apart from the measuring so each rule
here is tested on its own, and so the window, the report and the offer read ONE
decision (``CLAUDE.md``: one predicate, N callers).

**A track's verdict**, first that applies:

1. ``verified``: AccurateRip holds its v1 or v2 as the rip stands (the strongest
   matching confidence is named), or CTDB's per-track CRCs agree at the rip's own
   alignment and that agreement is not outvoted;
2. ``shifted``: it matches only with the audio moved, at the disc's offset
   (:func:`find_offset`), so the rip is good audio read at the wrong offset;
3. ``wrong``: a database holds this disc and its entry for the track is not ours:
   AccurateRip read whole and the checksum absent, or CTDB says it differs;
4. ``not_in_database``: neither database holds the disc;
5. ``not_determined``: nothing could be compared (a lookup failed, a checksum
   could not be computed), with the reason. Never a pass or a fail.

**The offset**, asked only when nothing matches as the rip stands (a rip whose
tracks match at 0 was read at the right offset, whatever else is wrong with it).
An offset is a candidate when at least two tracks fit it (one for a one-track
disc): their v1 equals a database checksum there, or their v2 could
(``ar_sweep.v2_may_be``); or when CTDB placed the disc there. Two independent
checks agreeing at one offset by chance is far rarer than a misread. Then v1 and
v2 are computed exactly (``ar_exact.py``) and only tracks that match exactly
count.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus.accuraterip_crc import AccurateRipCrcs
from platterpus.accuraterip_db_answer import AR_MATCHED, ArDbAnswer, answer_for
from platterpus.adapters.accuraterip_db import DbarLookup, LookupState
from platterpus.ctdb.matching import CtdbTrackResult, TrackVerdict
from platterpus.old_rip.ar_sweep import SweepPoint, v2_may_be
from platterpus.parsers.accuraterip_dbar import entries_for_track

VERIFIED: Final[str] = "verified"
SHIFTED: Final[str] = "shifted"
WRONG: Final[str] = "wrong"
NOT_IN_DATABASE: Final[str] = "not_in_database"
NOT_DETERMINED: Final[str] = "not_determined"
VERDICTS: Final[frozenset[str]] = frozenset(
    {VERIFIED, SHIFTED, WRONG, NOT_IN_DATABASE, NOT_DETERMINED}
)


@dataclass(frozen=True)
class TrackJudgement:
    """One track: its checksums as the rip stands, what each database said, the verdict.

    ``confidence`` is how many submissions agree (AccurateRip's strongest
    matching entry, or CTDB's agreeing submissions when only CTDB verified);
    ``None`` unless verified or shifted. ``by`` names the database that decided.
    """

    track: int
    crcs: AccurateRipCrcs | None
    ar_v1: ArDbAnswer
    ar_v2: ArDbAnswer
    ctdb: CtdbTrackResult | None
    verdict: str
    confidence: int | None = None
    by: str = ""
    reason: str = ""


@dataclass(frozen=True)
class OffsetFinding:
    """Where the rip matches when shifted: ``offset`` frames (samples), sign as CTDB's.

    ``+N`` means the rip carries N extra samples at the front: it was read N
    samples too late, and a corrected copy drops N at the front and adds N of
    silence at the end. ``crcs`` and ``answers`` are each track's checksums at
    that offset and AccurateRip's answer for them; ``tracks`` the ones that match.
    """

    offset: int
    tracks: tuple[int, ...]
    confidence: int
    crcs: Mapping[int, AccurateRipCrcs | None]
    answers: Mapping[int, ArDbAnswer]
    ctdb_agrees: bool = False


def best_answer(
    lookup: DbarLookup | None, track: int, crcs: AccurateRipCrcs | None
) -> tuple[ArDbAnswer, ArDbAnswer]:
    """AccurateRip's answer for a track's v1 and v2."""
    v1 = crcs.v1 if crcs is not None else None
    v2 = crcs.v2 if crcs is not None else None
    return answer_for(lookup, track, v1), answer_for(lookup, track, v2)


def _matched_confidence(*answers: ArDbAnswer) -> int | None:
    found = [a.confidence or 0 for a in answers if a.answer == AR_MATCHED]
    return max(found) if found else None


def judge_track(
    track: int,
    crcs: AccurateRipCrcs | None,
    lookup: DbarLookup | None,
    ctdb: CtdbTrackResult | None,
    *,
    ctdb_in_database: bool,
    shifted: OffsetFinding | None = None,
) -> TrackJudgement:
    """The verdict for one track, by the rules in the module docstring."""
    ar_v1, ar_v2 = best_answer(lookup, track, crcs)
    matched = _matched_confidence(ar_v1, ar_v2)

    def with_verdict(
        verdict: str, confidence: int | None = None, by: str = "", reason: str = ""
    ) -> TrackJudgement:
        return TrackJudgement(
            track, crcs, ar_v1, ar_v2, ctdb, verdict, confidence, by, reason
        )

    if matched is not None:
        return with_verdict(VERIFIED, matched, "AccurateRip")
    ctdb_match = (
        ctdb is not None
        and ctdb.verdict is TrackVerdict.MATCH
        and ctdb.offset == 0
        and not ctdb.outvoted
    )
    if ctdb_match and ctdb is not None:
        return with_verdict(VERIFIED, ctdb.confidence, "CTDB")
    if shifted is not None and track in shifted.tracks:
        answer = shifted.answers.get(track)
        return with_verdict(
            SHIFTED, answer.confidence if answer else None, "AccurateRip"
        )
    ctdb_shifted = (
        shifted is not None
        and shifted.ctdb_agrees
        and ctdb is not None
        and ctdb.verdict is TrackVerdict.MATCH
        and ctdb.offset == shifted.offset
        and not ctdb.outvoted
    )
    if ctdb_shifted and ctdb is not None:
        return with_verdict(SHIFTED, ctdb.confidence, "CTDB")
    ar_has_disc = lookup is not None and lookup.state is LookupState.FOUND
    ar_says_wrong = (
        ar_has_disc and lookup is not None and lookup.complete and crcs is not None
    )
    ctdb_says_wrong = ctdb is not None and ctdb.verdict is TrackVerdict.DIFFERS
    if ar_says_wrong or ctdb_says_wrong:
        by = "AccurateRip" if ar_says_wrong else "CTDB"
        return with_verdict(WRONG, by=by)
    ar_absent = lookup is not None and lookup.state is LookupState.NOT_IN_DATABASE
    if ar_absent and not ctdb_in_database:
        return with_verdict(NOT_IN_DATABASE)
    reason = ar_v2.reason or ar_v1.reason or "no database answer could be compared"
    return with_verdict(NOT_DETERMINED, reason=reason)


def database_crcs(lookup: DbarLookup | None, track: int) -> set[int]:
    """Every checksum AccurateRip holds for ``track`` (v1 or v2: the file does not say)."""
    if lookup is None or lookup.state is not LookupState.FOUND:
        return set()
    return {crc for crc, _ in entries_for_track(lookup.responses, track)}


def offset_candidates(
    sweep: Sequence[Mapping[int, SweepPoint]],
    lookup: DbarLookup | None,
    ctdb_offset: int | None,
) -> list[int]:
    """Offsets other than 0 worth computing exactly, most promising first.

    A track counts at an offset when a database checksum equals its v1 there, or
    could be its v2 there (``ar_sweep.v2_may_be``, a narrow band; the exact pass
    then decides).
    """
    tracks = len(sweep)
    needed = 1 if tracks == 1 else 2
    hits: dict[int, int] = {}
    for index, by_offset in enumerate(sweep):
        wanted = database_crcs(lookup, index + 1)
        if not wanted:
            continue
        for offset, point in by_offset.items():
            if offset and (
                point.v1 in wanted or any(v2_may_be(point, crc) for crc in wanted)
            ):
                hits[offset] = hits.get(offset, 0) + 1
    chosen = [o for o, count in hits.items() if count >= needed]
    if ctdb_offset and ctdb_offset not in chosen:
        chosen.append(ctdb_offset)
    return sorted(chosen, key=lambda o: (-hits.get(o, 0), abs(o), o))


def find_offset(
    exact: Mapping[tuple[int, int], AccurateRipCrcs | None],
    candidates: Sequence[int],
    lookup: DbarLookup | None,
    track_count: int,
    ctdb_offset: int | None,
) -> OffsetFinding | None:
    """The candidate offset at which the most tracks match exactly, or ``None``."""
    best: OffsetFinding | None = None
    for offset in candidates:
        crcs = {t: exact.get((t, offset)) for t in range(1, track_count + 1)}
        answers: dict[int, ArDbAnswer] = {}
        matched: list[int] = []
        confidence = 0
        for track, value in crcs.items():
            v1, v2 = best_answer(lookup, track, value)
            strongest = v2 if (v2.confidence or 0) >= (v1.confidence or 0) else v1
            answers[track] = strongest
            conf = _matched_confidence(v1, v2)
            if conf is not None:
                matched.append(track)
                confidence = max(confidence, conf)
        agrees = ctdb_offset == offset
        if not matched and not agrees:
            continue
        finding = OffsetFinding(
            offset, tuple(matched), confidence, crcs, answers, agrees
        )
        if best is None or (
            len(finding.tracks),
            finding.ctdb_agrees,
            finding.confidence,
        ) > (
            len(best.tracks),
            best.ctdb_agrees,
            best.confidence,
        ):
            best = finding
    return best


def disc_verdict(tracks: Sequence[TrackJudgement]) -> str:
    """The whole disc in one word: every track's verdict, or the worst present."""
    found = {t.verdict for t in tracks}
    if not tracks:
        return NOT_DETERMINED
    for verdict in (WRONG, SHIFTED, NOT_DETERMINED, NOT_IN_DATABASE):
        if verdict in found:
            return verdict
    return VERIFIED
