"""The one way Platterpus says how long is left: "About 25 min left (finishes about 9:40 PM)".

**Why one module.** The owner asked on 2026-12-04 for an estimate "not just for
normal rips … but also for testing things", and chose one design: **one
time-left line at every progress bar, in one form**. Before this, each screen
said it its own way: "· about 25m left" on the rip's status line, "about 20s
left in re-read 3" for the securing pass, "this can take a minute" for a search
whose timeout is ten minutes, "a few minutes" for a setup the guide calls twenty,
and a wall of section codes before a test run. One function now writes every
one of them, so they cannot drift apart again.

**The three forms, and when each is used.**

* **Before work starts, a range**: "About 2–3 h left (finishes about
  9:40–10:40 PM)". A figure made before anything is measured is a forecast from
  the drive's history or the rig's, and a single number would claim a precision
  it does not have.
* **While work runs, one smoothed figure**: "About 25 min left (finishes about
  9:40 PM)". The callers smooth it; :class:`Pacer` keeps the shown line from
  changing more often than about every ten seconds, so the clock time does not
  flicker.
* **When there is no basis yet**: "Time left: not known yet (measuring how fast
  the drive reads)". Unknown is never shown as zero or left blank: the reason,
  in a few words, says what would make it known.

**The clock time** is the local time, in the person's 12-hour or 24-hour form
as their locale says (``QLocale``): "9:40 PM" or "21:40". It is rounded to five
minutes once the time left is twenty minutes or more, because a projection to
the minute reads as a promise.

**A countdown is not an estimate.** A disc swap waits a fixed time; its line
(:func:`countdown_line`) gives the exact time left and drops "About".

Pure (the clock form is an argument; :func:`system_clock_is_24h` reads the
locale for the GUI's callers), and every function **never raises**: a time-left
line must never stop the work it describes.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

#: The longest time left a line will state: seven days. Past it the figure is a
#: model that has failed, and "about 62 hours left" is worse than "not known"
#: because the person cannot tell it is a bug (the rip's own ceiling,
#: ``rip_worker._ETA_MAX_REMAINING_S``, is one day; this is the outer guard for
#: every caller, and keeps the clock arithmetic far from ``datetime``'s limits).
MAX_SECONDS: Final[float] = 7 * 24 * 3600.0

#: How often, at most, a running figure's shown line changes (the owner's
#: "updated about every 10 s").
REFRESH_S: Final[float] = 10.0

#: From this much time left on, the clock time is rounded to five minutes.
_ROUND_CLOCK_FROM_S: Final[float] = 20 * 60.0

#: What every unknown line starts with, so a test or a reader can find them.
NOT_KNOWN: Final[str] = "Time left: not known yet"

_EN_DASH: Final[str] = "–"


@dataclass(frozen=True)
class TimeLeft:
    """How long is left: a range, one figure, or unknown with its reason.

    ``low_s`` and ``high_s`` are seconds; both ``None`` means unknown, and then
    ``reason`` says why in a few words. A single figure has ``low_s == high_s``.
    Build one with :meth:`point`, :meth:`between` or :meth:`unknown`.
    """

    low_s: float | None
    high_s: float | None
    reason: str = ""

    @classmethod
    def point(cls, seconds: float) -> TimeLeft:
        """One figure: the smoothed time left while work runs."""
        return cls(seconds, seconds)

    @classmethod
    def between(cls, low_s: float, high_s: float) -> TimeLeft:
        """A range: the forecast before work starts."""
        return cls(low_s, high_s)

    @classmethod
    def unknown(cls, reason: str) -> TimeLeft:
        """No basis yet; ``reason`` in a few words ("measuring the drive's speed")."""
        return cls(None, None, reason)

    @property
    def kind(self) -> str:
        """``"unknown"``, ``"point"`` or ``"range"``, after the sanity checks."""
        bounds = _bounds(self)
        if bounds is None:
            return "unknown"
        low, high = bounds
        return "point" if _amount(low) == _amount(high) else "range"

    def rebased(self, elapsed_s: float) -> TimeLeft:
        """This forecast, ``elapsed_s`` later: both bounds less the time gone.

        Used while a forecast made before the work started is still the only
        figure (the rip's first seconds, a run whose sections have no measure
        yet). Once the time gone passes the high bound the forecast has been
        overtaken, and the line says so rather than "About 5 s left" for an hour.
        """
        bounds = _bounds(self)
        if bounds is None or not _finite(elapsed_s):
            return self
        low, high = bounds
        gone = max(0.0, float(elapsed_s))
        if high - gone < 1.0:
            return TimeLeft.unknown("taking longer than the estimate")
        return TimeLeft(max(1.0, low - gone), high - gone)


def _finite(value: object) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _bounds(left: TimeLeft) -> tuple[float, float] | None:
    """``(low, high)`` when ``left`` states a sane figure, else ``None``."""
    low_in, high_in = left.low_s, left.high_s
    if not (_finite(low_in) and _finite(high_in)):
        return None
    if not (isinstance(low_in, int | float) and isinstance(high_in, int | float)):
        return None  # unreachable after `_finite`; it narrows the type for mypy
    low, high = float(low_in), float(high_in)
    if low > high:
        low, high = high, low
    if low < 0 or high > MAX_SECONDS:
        return None
    return low, high


def _amount(seconds: float) -> str:
    """A time left as a person says it: "40 s", "25 min", "1 h 5 min", "3 h".

    Under a minute, to five seconds (at least five); under an hour, to the
    minute; from an hour, to five minutes.
    """
    if seconds < 57.5:
        return f"{max(5, int(round(seconds / 5) * 5))} s"
    if seconds < 3600 - 30:
        return f"{max(1, int(round(seconds / 60)))} min"
    rounded = int(round(seconds / 300) * 300)
    hours, rest = divmod(rounded, 3600)
    minutes = rest // 60
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def _range_amount(low: float, high: float) -> str:
    """A range as a person says it: "2–3 h", "40–55 min", "45 min–1 h 30 min"."""
    if low >= 2 * 3600:
        low_h = max(1, math.floor(low / 3600))
        high_h = max(low_h, math.ceil(high / 3600))
        if low_h == high_h:
            return f"{low_h} h"
        return f"{low_h}{_EN_DASH}{high_h} h"
    low_text, high_text = _amount(low), _amount(high)
    if low_text == high_text:
        return low_text
    if (
        low_text.endswith(" min")
        and high_text.endswith(" min")
        and " h " not in low_text
        and " h " not in high_text
    ):
        return f"{low_text[:-4]}{_EN_DASH}{high_text}"
    if low_text.endswith(" s") and high_text.endswith(" s"):
        return f"{low_text[:-2]}{_EN_DASH}{high_text}"
    return f"{low_text}{_EN_DASH}{high_text}"


def span_text(low_s: float, high_s: float) -> str:
    """A duration range as a person says it ("2–3 h", "40–55 min"). Never raises.

    The amount the time-left line uses, for a place that states a duration
    without a clock (a test's length in the Run tests list).
    """
    bounds = _bounds(TimeLeft(low_s, high_s))
    if bounds is None:
        return "an unknown time"
    return _range_amount(*bounds)


def _round_clock(when: datetime, left_s: float) -> datetime:
    """The finish time as it is said: to five minutes from twenty minutes left."""
    step = 300 if left_s >= _ROUND_CLOCK_FROM_S else 60
    seconds = when.minute * 60 + when.second + when.microsecond / 1e6
    rounded = int(round(seconds / step) * step)
    return when.replace(minute=0, second=0, microsecond=0) + timedelta(seconds=rounded)


def clock_text(when: datetime, *, twenty_four_hour: bool) -> str:
    """A time of day as the person's locale writes it: "9:40 PM" or "21:40"."""
    if twenty_four_hour:
        return f"{when.hour:02d}:{when.minute:02d}"
    hour = when.hour % 12 or 12
    return f"{hour}:{when.minute:02d} {'AM' if when.hour < 12 else 'PM'}"


def _clock_range(first: datetime, last: datetime, *, twenty_four_hour: bool) -> str:
    """ "9:40–10:40 PM", "11:40 PM–12:40 AM" or "21:40–22:40"."""
    a = clock_text(first, twenty_four_hour=twenty_four_hour)
    b = clock_text(last, twenty_four_hour=twenty_four_hour)
    if a == b:
        return a
    if not twenty_four_hour and a[-3:] == b[-3:]:
        a = a[:-3]
    return f"{a}{_EN_DASH}{b}"


def line(left: TimeLeft, now: datetime, *, twenty_four_hour: bool) -> str:
    """THE time-left line, in the one form every progress bar uses. Never raises.

    ``now`` is the local time the figure is measured from; the finish clock is
    ``now`` plus the time left.
    """
    try:
        bounds = _bounds(left)
        if bounds is None:
            reason = " ".join(str(left.reason or "").split())
            return f"{NOT_KNOWN} ({reason})" if reason else f"{NOT_KNOWN}."
        low, high = bounds
        if _amount(low) == _amount(high):
            finish = _round_clock(now + timedelta(seconds=high), high)
            return (
                f"About {_amount(high)} left (finishes about "
                f"{clock_text(finish, twenty_four_hour=twenty_four_hour)})"
            )
        first = _round_clock(now + timedelta(seconds=low), low)
        last = _round_clock(now + timedelta(seconds=high), high)
        return (
            f"About {_range_amount(low, high)} left (finishes about "
            f"{_clock_range(first, last, twenty_four_hour=twenty_four_hour)})"
        )
    except (ArithmeticError, ValueError, TypeError, AttributeError):
        return f"{NOT_KNOWN} (the figure could not be worked out)"


def countdown_line(seconds: float, now: datetime, *, twenty_four_hour: bool) -> str:
    """A fixed wait's exact time left: "11 min 40 s left (until 9:40 PM)". Never raises.

    A countdown is a deadline, not a forecast, so it says no "About" and keeps
    its seconds.
    """
    try:
        if not _finite(seconds) or seconds > MAX_SECONDS:
            return f"{NOT_KNOWN} (the wait has no limit)"
        left = max(0, int(math.ceil(seconds)))
        hours, rest = divmod(left, 3600)
        minutes, secs = divmod(rest, 60)
        if hours:
            amount = f"{hours} h {minutes:02d} min"
        elif minutes:
            amount = f"{minutes} min {secs:02d} s"
        else:
            amount = f"{secs} s"
        until = clock_text(
            now + timedelta(seconds=left), twenty_four_hour=twenty_four_hour
        )
        return f"{amount} left (until {until})"
    except (ArithmeticError, ValueError, TypeError):
        return f"{NOT_KNOWN} (the wait could not be worked out)"


def from_progress(
    done: float, total: float, elapsed_s: float, *, unit: str
) -> TimeLeft:
    """Time left from work done over time gone: bytes, tracks or files. Never raises.

    ``unit`` names what is counted, for the reason when nothing is done yet
    ("no track checked yet"). A straight-line projection, the basis the owner
    named for the CTDB check, the repair, the FLAC check, the transcode and the
    disc image.
    """
    if not (_finite(done) and _finite(total) and _finite(elapsed_s)):
        return TimeLeft.unknown(f"no {unit} done yet")
    if total <= 0 or done <= 0 or elapsed_s <= 0:
        return TimeLeft.unknown(f"no {unit} done yet")
    if done >= total:
        return TimeLeft.point(0.0)
    return TimeLeft.point(elapsed_s * (total - done) / done)


def system_clock_is_24h() -> bool:
    """Whether the person's locale writes the time on a 24-hour clock.

    Read from ``QLocale.system()``'s short time format: a 12-hour format carries
    an AM/PM marker ("h:mm AP"), a 24-hour one does not ("HH:mm"). False (the
    12-hour clock) when Qt cannot be asked. Never raises.
    """
    try:
        from PySide6.QtCore import QLocale

        form = QLocale.system().timeFormat(QLocale.FormatType.ShortFormat)
    except (ImportError, RuntimeError):
        return False
    return "a" not in form.lower()


def line_now(left: TimeLeft) -> str:
    """:func:`line` at this moment, in the person's own clock form. GUI callers."""
    return line(
        left, datetime.now().astimezone(), twenty_four_hour=system_clock_is_24h()
    )


class Pacer:
    """Says when a running figure's shown line should change: about every 10 s.

    A worker reports its time left many times a second; showing each one would
    move the finish clock every tick. A new line is let through at once when
    nothing is shown yet, when the KIND changes (unknown, one figure, a range) or
    an unknown's reason changes, and otherwise only once :data:`REFRESH_S` has
    passed. Pure: the caller passes its monotonic clock.
    """

    def __init__(self, interval_s: float = REFRESH_S) -> None:
        self._interval_s: float = interval_s
        self._shown: TimeLeft | None = None
        self._shown_at: float | None = None

    def reset(self) -> None:
        """Forget what is shown: the next figure is let through at once."""
        self._shown = None
        self._shown_at = None

    def offer(self, left: TimeLeft, now_s: float) -> bool:
        """Whether ``left`` should replace what is shown, at monotonic ``now_s``."""
        shown, at = self._shown, self._shown_at
        if (
            shown is None
            or at is None
            or shown.kind != left.kind
            or (left.kind == "unknown" and shown.reason != left.reason)
            or now_s - at >= self._interval_s
            or now_s < at
        ):
            self._shown, self._shown_at = left, now_s
            return True
        return False
