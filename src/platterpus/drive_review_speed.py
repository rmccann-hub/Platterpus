# SPDX-License-Identifier: GPL-3.0-only
"""The drive review's line about reading speed (TASKS R457, R310).

A drive review measures everything again and says, part by part, what stayed the same
and what changed. Whether the drive reads slower when asked is one of those parts. It is
compared by the **answer**, never by the speeds beside it: 33.8× and 34.1× on two discs
are the same drive, and a review that called that a change would teach the reader to
skip the line that says one.

Pure, never raises.
"""

from __future__ import annotations

from platterpus import speed_answer
from platterpus.drive_review import (
    CHANGED,
    NEW,
    NOT_MEASURED,
    PART_SPEED,
    SAME,
    ReviewItem,
)
from platterpus.speed_answer import NOT_DETERMINED, SpeedAnswer


def speed_item(
    before: SpeedAnswer | None,
    after: SpeedAnswer | None,
    error: str = "",
    kept: SpeedAnswer | None = None,
) -> ReviewItem:
    """The line for one re-check: the answer saved before, and what came back now.

    ``kept`` is what the profile holds afterwards, which is neither of the two when they
    contradict each other under one firmware (``speed_answer.keep``).
    """
    if after is None:
        return ReviewItem(PART_SPEED, NOT_MEASURED, note=error)
    if after.state == NOT_DETERMINED:
        why = speed_answer.WHY_WORDS.get(after.why, "it could not tell")
        return ReviewItem(PART_SPEED, NOT_MEASURED, note=why)
    now = speed_answer.words(after)
    if before is None or before.state == NOT_DETERMINED:
        return ReviewItem(PART_SPEED, NEW, after=now)
    if before.state == after.state:
        return ReviewItem(PART_SPEED, SAME, after=now)
    open_again = kept is not None and kept.state == NOT_DETERMINED
    return ReviewItem(
        PART_SPEED,
        CHANGED,
        before=speed_answer.words(before),
        after=now,
        note="Neither is used until the next check." if open_again else "",
    )
