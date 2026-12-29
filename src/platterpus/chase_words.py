# SPDX-License-Identifier: GPL-3.0-only
"""What the log pane says of one track's verified-read chase (TASKS R7, R448).

Split from ``workers/verified_read_run.py``, which runs the reads. Pure; never raises.
"""

from __future__ import annotations

from platterpus.chase_record import STOPPED_TIME_BUDGET
from platterpus.report_types import VerifiedReadChaseBlock
from platterpus.verified_read_chase import (
    CHASE_KEPT_REBUILT,
    CHASE_KEPT_VERIFIED,
    CHASE_NONE_VERIFIED,
    CHASE_STOPPED,
)


def chase_sentence(number: int, block: VerifiedReadChaseBlock) -> str:
    """The log pane's one line about a track's chase. Never raises."""
    tried = len(block.get("attempts") or [])
    limit = block.get("attempt_limit", 0)
    outcome = block.get("outcome", "")
    if outcome == CHASE_KEPT_REBUILT:
        seconds = len(block["rebuild"]["seconds"])
        return (
            f"[verified read] track {number}: rebuilt from {block['rebuild']['reads']} "
            f"reads that differ in {seconds} second{'' if seconds == 1 else 's'}; "
            "AccurateRip confirms it by both checksums, so it replaces the read it "
            "did not verify."
        )
    if outcome == CHASE_KEPT_VERIFIED:
        return (
            f"[verified read] track {number}: single read {block.get('kept_attempt')} "
            f"of up to {limit} matches AccurateRip; kept it in place of a read "
            "AccurateRip did not verify."
        )
    said = {
        CHASE_NONE_VERIFIED: f"none of {tried} single read(s) matched AccurateRip",
        CHASE_STOPPED: f"stopped after {tried} single read(s)",
    }.get(outcome, f"not re-read singly ({outcome})")
    if block.get("stopped_reason") == STOPPED_TIME_BUDGET:
        said += (
            f", within its time budget of {block.get('time_budget_seconds')} s "
            f"(up to {limit} reads)"
        )
    return f"[verified read] track {number}: {said}; the album keeps the read it had."
