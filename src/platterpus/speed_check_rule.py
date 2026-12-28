# SPDX-License-Identifier: GPL-3.0-only
"""Did the drive read slower when it was asked to? The rule, from timed reads (R457).

``adapters/speed_check_probe`` has cyanrip read the same place on the disc a few times
and notes, for each progress line, when it came and how far the read had got. This
module says what the reads mean (:func:`judge`); ``speed_check_place`` says where on the
disc they are. It decides only what the reads show; a wrong *yes* or *no* would be
acted on for every later disc, so everything else is *not determined* with its reason.

**The reads, in order.** At the drive's own speed; then asked for 4x. What the second
shows is never believed on its own:

* *No slower*, or something in between: asked for 4x once more (:func:`ask_again`),
  half a minute after the first request, for a drive that takes long to change.
* *Clearly slower*: asked back up to the drive's best. A drive can slow down by itself,
  and the test rig's does (its cap moved between 40x and 14x on one disc, TASKS R255);
  one that slowed because it was asked comes back when it is asked. This also puts the
  speed back, which cyanrip before its ``.42`` does not do.

**What could mislead it, and what answers that:**

* *Spinning up, and a drive slow to change:* each read lasts :data:`READ_S` seconds
  and only the last :data:`WINDOW_S` count, and 4x is asked for twice before *no slower*
  is believed.
* *A drive that changes in the middle of that:* the window's two halves must agree
  (:data:`STEADY_SHARE`).
* *The outer part of a disc reads faster than the inner:* speeds are only ever
  compared over the same stretch of audio, and the place is near the end of the disc,
  where a drive's own speed is highest and 4x shows most.
* *A scratch that slows every read:* the same stretch is slow in the first read too.
* *The drive's memory:* it holds up to about 16 MB, 95 s of audio, and could give the
  last of one read to the next at any speed. The first read has nothing before it to
  be given. The one that asks back up is only judged beyond where the slow one stopped,
  and compared with the first there. A read handed over from memory is a *fast* one,
  so it can never pass for obeying.
* *A drive that rounds 4x up to its own lowest speed* has obeyed: what it came down to
  is saved beside the answer (``speed_answer.drive_obeys`` says what that is worth).

**The margins, from the filed measurements** (the BDR-209D, which ignores every
request; our ``evidence`` branch, read 2026-12-28): of 206 tracks read twice with no
speed asked for, 98% came out between 0.97 and 1.12 of the first read (R456); with
paranoia off, as this check reads, five reads of one track gave 16.5x to 17.1x and three
of another 15.3x to 15.7x. A drive that obeys goes from 8x or more to 4x, one half or
less. :data:`FELL_SHARE` (0.7) lies midway; nothing up to :data:`SAME_SHARE` is called.

Pure: no Qt, no clock, no file. Never raises (a ``hypothesis`` property holds it).
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

from platterpus import speed_answer
from platterpus.speed_answer import ASKED_X, IGNORES, NOT_DETERMINED, OBEYS

log = logging.getLogger(__name__)

#: How long each read lasts, from its first progress line, and how much of its end
#: counts. Ten seconds to settle in; and ten to measure, because cyanrip reads 2 s of
#: audio at a time, so at 4x five seconds (half a window) are still ten of those.
READ_S: Final[float] = 20.0
WINDOW_S: Final[float] = 10.0
#: A read that ended before this did not last long enough to count.
_ENOUGH_S: Final[float] = 0.9 * READ_S
#: The fewest progress lines a window may rest on; cyanrip prints about four a second.
_MIN_SAMPLES: Final[int] = 6

#: The two halves of a window agree when the slower is at least this share of the
#: faster. At 4x a half is ten of cyanrip's 2 s steps, give or take one: 0.8.
STEADY_SHARE: Final[float] = 0.8

#: At or below this share of its own speed over the same stretch, the drive slowed.
FELL_SHARE: Final[float] = 0.7
#: From this share to :data:`FASTER_SHARE`, it read the same: the repeats' own spread
#: (0.97 to 1.12), widened by one 2 s step in a window at 8x, about 3%.
SAME_SHARE: Final[float] = 0.94
FASTER_SHARE: Final[float] = 1.15
#: And it came back when asked to, at this share of its first speed or more.
BACK_SHARE: Final[float] = 0.8

#: "No slower" says something only of a drive that was reading faster than its own
#: lowest speed could be. 8x is the lowest many drives have, so a drive at about 8x may
#: be doing all it can; above this it is not. The BDR-209D in its 14x state, measured at
#: 8.6x at the outer edge, is just above it.
IGNORES_ABOVE_X: Final[float] = 8.3
#: Slower than this share of what was asked for is not obeying: something else is slow.
_UNDER_ASKED_SHARE: Final[float] = 0.75
#: No CD drive reads past this.
_MAX_X: Final[float] = 100.0
#: Two reads are compared over at least this share of the later one's window.
_MIN_OVERLAP: Final[float] = 0.4


@dataclass(frozen=True)
class Sample:
    """One progress line: when it came, and how much audio had been read by then."""

    at_s: float
    audio_s: float


@dataclass(frozen=True)
class TimedRead:
    """One of the reads: its samples in order, and what cyanrip said about it."""

    samples: tuple[Sample, ...] = ()
    #: cyanrip counted a read error in it.
    read_errors: bool = False


@dataclass(frozen=True)
class Verdict:
    """What the reads show, before the drive, the day and the firmware are added."""

    state: str
    own_x: float | None = None
    at_asked_x: float | None = None
    why: str = speed_answer.WHY_NONE


def _usable(read: TimedRead) -> list[Sample]:
    """The samples that go forward in both time and audio, the rest left out."""
    kept: list[Sample] = []
    for sample in read.samples:
        if not (math.isfinite(sample.at_s) and math.isfinite(sample.audio_s)):
            continue
        if kept and (sample.at_s <= kept[-1].at_s or sample.audio_s < kept[-1].audio_s):
            continue
        kept.append(sample)
    return kept


def _time_at(samples: Sequence[Sample], audio_s: float) -> float | None:
    """When the read passed ``audio_s``, between the two samples around it."""
    before: Sample | None = None
    for sample in samples:
        if sample.audio_s >= audio_s:
            if before is None:
                return sample.at_s if sample.audio_s == audio_s else None
            step = sample.audio_s - before.audio_s
            if step <= 0:
                return sample.at_s
            share = (audio_s - before.audio_s) / step
            return before.at_s + (sample.at_s - before.at_s) * share
        before = sample
    return None


def speed_over(samples: Sequence[Sample], from_s: float, to_s: float) -> float | None:
    """The speed over one stretch of audio; None where the read does not cover it."""
    start, end = _time_at(samples, from_s), _time_at(samples, to_s)
    if start is None or end is None or end <= start or to_s <= from_s:
        return None
    return (to_s - from_s) / (end - start)


def last_window(samples: Sequence[Sample]) -> list[Sample]:
    """The samples of the read's last :data:`WINDOW_S`; empty for too short a read."""
    if not samples or samples[-1].at_s - samples[0].at_s < _ENOUGH_S:
        return []
    window = [s for s in samples if s.at_s >= samples[-1].at_s - WINDOW_S]
    return window if len(window) >= _MIN_SAMPLES else []


def halves(window: Sequence[Sample]) -> tuple[float, float] | None:
    """A window's speed in its first half and in its second; None for too few lines."""
    first, last = window[0], window[-1]
    middle_s = (first.at_s + last.at_s) / 2
    middle = min(window, key=lambda s: abs(s.at_s - middle_s))
    if not first.at_s < middle.at_s < last.at_s:
        return None
    return (
        (middle.audio_s - first.audio_s) / (middle.at_s - first.at_s),
        (last.audio_s - middle.audio_s) / (last.at_s - middle.at_s),
    )


def _average(window: Sequence[Sample]) -> float:
    first, last = window[0], window[-1]
    return (last.audio_s - first.audio_s) / (last.at_s - first.at_s)


def _steady_speed(window: Sequence[Sample]) -> float | None:
    """The window's speed when its two halves agree, else None."""
    both = halves(window)
    if both is None or max(both) <= 0 or min(both) < max(both) * STEADY_SHARE:
        return None
    return _average(window)


def _own_over(
    own: Sequence[Sample], from_s: float, to_s: float, window: Sequence[Sample]
) -> float | None:
    """The first read's speed over a stretch, cut to what that read covers.

    A read that ran a little faster than the first ends beyond it. None when less
    than :data:`_MIN_OVERLAP` of the window's audio is left to compare.
    """
    low, high = max(from_s, own[0].audio_s), min(to_s, own[-1].audio_s)
    if high - low < _MIN_OVERLAP * (window[-1].audio_s - window[0].audio_s):
        return None
    return speed_over(own, low, high)


def _unknown(
    why: str, own_x: float | None = None, at_asked_x: float | None = None
) -> Verdict:
    return Verdict(NOT_DETERMINED, own_x, at_asked_x, why)


def ask_again(verdict: Verdict) -> bool:
    """Whether to ask for 4x once more before believing ``verdict``.

    A drive that takes 20 s to change shows no fall, or half of one, in the first read.
    Not where the drive itself said no, nor where the disc is what stands in the way.
    """
    if verdict.state == IGNORES:
        return verdict.why != speed_answer.WHY_REFUSED
    return verdict.why in (speed_answer.WHY_UNSTEADY, speed_answer.WHY_SMALL_FALL)


def judge(
    own: TimedRead,
    asked: TimedRead,
    back: TimedRead | None = None,
    *,
    refused: bool = False,
) -> Verdict | None:
    """What the reads show; **None when the read back up is needed to say**.

    ``own`` is the read with no speed asked for, ``asked`` the one asked for
    :data:`~platterpus.speed_answer.ASKED_X`, ``back`` the one asked for the drive's
    best again. ``refused``: the drive answered the request for 4x with an error.
    With ``back`` given the answer is never None. Never raises.
    """
    try:
        return _judge(own, asked, back, refused)
    except Exception:  # noqa: BLE001 — a policy helper must never crash drive setup
        log.exception("could not judge the drive's speed check")
        return _unknown(speed_answer.WHY_UNSTEADY)


def _judge(
    own: TimedRead, asked: TimedRead, back: TimedRead | None, refused: bool
) -> Verdict | None:
    first, second = _usable(own), _usable(asked)
    if own.read_errors or asked.read_errors or (back is not None and back.read_errors):
        return _unknown(speed_answer.WHY_READ_ERRORS)
    window = last_window(second)
    if not last_window(first) or not window:
        return _unknown(speed_answer.WHY_SHORT)
    now_x = _steady_speed(window)
    if now_x is None:
        return _unknown(speed_answer.WHY_UNSTEADY)
    # Over the SAME stretch of audio, so that neither a scratch there nor its place on
    # the disc can pass for the drive's doing.
    was_x = _own_over(first, window[0].audio_s, window[-1].audio_s, window)
    if was_x is None:
        return _unknown(speed_answer.WHY_UNSTEADY)
    if not (0 < was_x <= _MAX_X and 0 < now_x <= _MAX_X):
        return _unknown(speed_answer.WHY_IMPLAUSIBLE)
    was, now = round(was_x, 2), round(now_x, 2)
    share = now_x / was_x
    if share > FASTER_SHARE:
        return _unknown(speed_answer.WHY_FASTER, was, now)
    if share >= SAME_SHARE:
        if refused:
            return Verdict(IGNORES, was, now, speed_answer.WHY_REFUSED)
        if now_x >= IGNORES_ABOVE_X:
            return Verdict(IGNORES, was, now)
        return _unknown(speed_answer.WHY_ALREADY_SLOW, was, now)
    if share > FELL_SHARE:
        return _unknown(speed_answer.WHY_SMALL_FALL, was, now)
    if refused:
        # It said no and slowed all the same: the request is not what did it.
        return _unknown(speed_answer.WHY_REFUSED, was, now)
    if now_x < ASKED_X * _UNDER_ASKED_SHARE:
        return _unknown(speed_answer.WHY_TOO_SLOW, was, now)
    if back is None:
        return None
    third = _usable(back)
    last = last_window(third)
    if not last or _steady_speed(last) is None:
        return _unknown(speed_answer.WHY_NOT_BACK, was, now)
    # Past the end of the second read, so that nothing here can come from the drive's
    # memory of it, and set against the first read of that same audio.
    from_s = max(last[0].audio_s, second[-1].audio_s)
    to_s = min(last[-1].audio_s, first[-1].audio_s)
    before = _own_over(first, from_s, to_s, last)
    after = speed_over(third, from_s, to_s)
    if before is None or after is None or after < BACK_SHARE * before:
        return _unknown(speed_answer.WHY_NOT_BACK, was, now)
    # What it reads at by itself is its settled speed, which the stretch above, early
    # in the first read, may be a little short of.
    own_x = min(_average(last_window(first)), _MAX_X)
    return Verdict(OBEYS, round(own_x, 2), now)
