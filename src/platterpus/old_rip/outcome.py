# SPDX-License-Identifier: GPL-3.0-only
"""Turn whatever a Check-an-old-rip job returned into the report's text (TASKS R204).

The worker's ``done`` signal carries one of four things: the check
(``check.OldRipCheck``), the corrected copies' outcome (``fix_offset.FixOutcome``),
the repair's (``repair_copy.RepairCopyOutcome``), or a sentence saying why the job
could not start (the folder failed validation, numpy is missing). The window shows
the result and saves it; a fix or a repair is APPENDED to the check's report, so
one file tells the whole story of one old rip: what was found, and what was done
about it.

Pure; never raises. :func:`outcome_text` returns the full text, the one-line
summary the window announces, and the check when the outcome was one.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from platterpus.accuraterip_db_answer import AR_MATCHED, ArDbAnswer
from platterpus.ctdb.repair_types import RepairStatus
from platterpus.ctdb.verify import Verdict
from platterpus.old_rip.check import OldRipCheck
from platterpus.old_rip.fix_offset import FixOutcome
from platterpus.old_rip.repair_copy import RepairCopyOutcome
from platterpus.old_rip.wording import disc_sentence, report_text


@dataclass(frozen=True)
class Shown:
    """What the window shows: the whole text, its headline, and the check if any."""

    text: str
    summary: str
    check: OldRipCheck | None = None


def _answer_words(v1: ArDbAnswer, v2: ArDbAnswer) -> str:
    matched = [a.confidence or 0 for a in (v1, v2) if a.answer == AR_MATCHED]
    if matched:
        return f"AccurateRip verifies it, confidence {max(matched):,}"
    return f"AccurateRip does not verify it ({v2.reason or v1.reason or 'no answer'})"


def fix_lines(outcome: FixOutcome) -> tuple[str, list[str]]:
    """The headline and lines for the corrected copies."""
    if outcome.cancelled:
        return (
            "ⓘ Writing the corrected copies was stopped; the new folder was removed.",
            [],
        )
    if not outcome.done:
        return (
            f"⚠ The corrected copies were not kept: {outcome.reason}. The new folder "
            "was removed, and the originals are unchanged.",
            [],
        )
    lines = [
        f"✓ Track {track}: corrected copy decodes to exactly the shifted audio; "
        f"{_answer_words(v1, v2)}."
        for track, _crcs, v1, v2 in outcome.tracks
    ]
    head = (
        f"✓ Corrected copies of {len(outcome.files)} file(s) written to "
        f"{outcome.destination}, each verified. The originals are unchanged."
    )
    return head, lines


def repair_lines(outcome: RepairCopyOutcome) -> tuple[str, list[str]]:
    """The headline and lines for the repair into a new folder."""
    if outcome.cancelled:
        return "ⓘ The repair was stopped; the new folder was removed.", []
    record = outcome.result.repair if outcome.result is not None else None
    if not outcome.kept or record is None or record.status is not RepairStatus.REPAIRED:
        return (
            f"⚠ CTDB could not repair this rip: {outcome.reason or 'no reason given'}. "
            "The new folder was removed, and the originals are unchanged.",
            [],
        )
    after = outcome.result.after_repair if outcome.result is not None else None
    agrees = after is not None and after.verdict is Verdict.MATCH and not after.outvoted
    lines = [
        f"✓ Track {row.track}: {sum(1 for w in record.words if w.track == row.track):,} "
        f"sample value(s) repaired toward CTDB's strongest entry (confidence "
        f"{record.confidence:,}), proved before the copy was kept."
        for row in record.tracks
    ]
    check_line = (
        f"✓ CTDB, asked again about the repaired copies: {after.message}"
        if agrees and after is not None
        else f"⚠ CTDB, asked again about the repaired copies: {after.message if after else 'not asked'}"
    )
    head = f"✓ Repaired copies written to {outcome.destination}. The originals are unchanged."
    return head, lines + [check_line]


def outcome_text(
    outcome: object, previous: str, *, version: str, when: datetime
) -> Shown:
    """The window's text for a job's outcome; a fix or repair is appended to ``previous``."""
    if isinstance(outcome, OldRipCheck):
        return Shown(
            report_text(outcome, when, version=version), disc_sentence(outcome), outcome
        )
    if isinstance(outcome, FixOutcome):
        head, lines = fix_lines(outcome)
    elif isinstance(outcome, RepairCopyOutcome):
        head, lines = repair_lines(outcome)
    else:
        head, lines = f"⚠ {outcome}", []
    stamp = f"{when.strftime('%Y-%m-%d %H:%M:%S')} UTC"
    section = "\n".join([f"{stamp}: {head}", *lines]) + "\n"
    text = f"{previous.rstrip()}\n\n{section}" if previous else section
    return Shown(text, head)
