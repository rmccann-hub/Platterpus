# SPDX-License-Identifier: GPL-3.0-only
"""The programs that check and copy a finished album, which a closing window ends.

**Why** (TASKS R522, an outside read of our code, 2026-12-28). After a rip, ``flac``
and ``ffmpeg`` check the album and make its copies, on threads that end with the app.
The programs they had started did not: closing the window during the copies left an
``ffmpeg`` working on a file nobody would use, for a minute or more, and beside it a
half-made ``01.mp3.transcode.tmp``.

So each of them runs under one :class:`~platterpus.killable.KillableJob`, and the close
calls :func:`end_all`: what runs is killed, and nothing more is started. The threads
then remove their own temporary files, as they do after any failure.

**Which programs may be here.** Only one that reads, or that writes to a temporary name
of its own, because a kill can come at any byte. A program that changes a FLAC master in
place (``metaflac`` through ``adapters/flac_rewrite.py``) stays out, on purpose: it takes
a moment, and the close gives it that moment.
"""

from __future__ import annotations

import logging
from typing import Final

from platterpus.killable import KillableJob

log = logging.getLogger(__name__)

#: What a run that the close ended says of itself, in place of a tool's failure.
ENDED_BY_CLOSE: Final[str] = "ended because Platterpus was closed"

_job: KillableJob = KillableJob("after-rip programs")


def job() -> KillableJob:
    """The job these programs run under. Ask each time; do not keep it."""
    return _job


def end_all() -> int:
    """Kill what runs and refuse every later one: the window is closing. Never waits.

    How many were running, so the close waits for their threads only when there are any.
    """
    running = _job.live_count()
    _job.cancel()
    return running


def begin_again() -> None:
    """A fresh job, for a test that outlives a window it closed. The app never does."""
    global _job
    _job = KillableJob("after-rip programs")


__all__ = ["ENDED_BY_CLOSE", "begin_again", "end_all", "job"]
