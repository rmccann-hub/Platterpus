# SPDX-License-Identifier: GPL-3.0-only
"""A date or a time a person reads in a window, written the way their system writes it.

**Why this exists** (TASKS R514, the owner, 2026-12-28: *"yes, do the shared look"*).
The look asks for a date nobody can read the wrong way round, *Fri Jan 8, 2027*, and
for *2:05 PM*. The windows wrote ``2027-01-08`` and ``14:05:09``, which is how a
record is written. Each window did it on its own, so this is the one place.

**The person's own system decides**, through Qt's ``QLocale.system()``. On Linux that
reads the setting for dates and times (``LC_TIME``, which the desktop's region page
sets), apart from the language. So somebody whose system is in English with German
dates gets ``08.01.27`` and ``14:05``. Two systems get the look's own date instead of
Qt's short one:

* **an American one**, whose short form is ``1/8/27``, the first of August in most
  other countries;
* **one that names no country at all** (``C``, ``POSIX``, or a name Qt does not know).
  Qt then writes ``8 01 2027``, which nobody uses. Its clock is the 24-hour one.

**Only for windows, never for a record.** A log, a report, a JSON file, a file's name,
a handshake lap and everything cyanrip or EAC reads keep the one form that sorts and
that every machine reads alike. ``tests/test_local_time.py`` holds which files may
import this module, and that nothing else in ``ui/`` writes a date on its own.

Every function returns ``""`` for a moment it cannot read, so each caller says in its
own words what it does not know. Nothing here raises: a disk can hold a file dated
before the year 1, which no calendar here can, and that one file must not stop the
window that lists it.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import UTC, datetime
from typing import Final

from PySide6.QtCore import QDate, QLocale, QTime

#: The look's date: ``Fri Jan 8, 2027``. The day's name and the month in letters
#: leave no order to guess.
_AMERICAN_DATE: Final[str] = "ddd MMM d, yyyy"

#: The time zone in Qt's long time form (``h:mm:ss Ap tttt``), with the brackets,
#: comma and spaces around it. The long form is the one that has seconds; a person
#: looking at their own clock does not need its zone.
_ZONE: Final[re.Pattern[str]] = re.compile(r"[\s,]{0,3}[(\[]?t{1,4}[)\]]?[\s,]{0,3}")

#: What Unicode calls a letter written from right to left: Hebrew's kind, and Arabic's.
_RIGHT_TO_LEFT: Final[frozenset[str]] = frozenset({"R", "AL"})

_SHORT: Final = QLocale.FormatType.ShortFormat
_LONG: Final = QLocale.FormatType.LongFormat


def day(moment: datetime | float | str, locale: QLocale | None = None) -> str:
    """The date: ``Fri Jan 8, 2027`` in the US, ``08.01.27`` in Germany; ``""`` if unread.

    ``moment`` is a ``datetime``, seconds since 1970 (a file's date), or the text a
    record holds (``2027-01-08T19:05:09+00:00``). ``locale`` is for tests.
    """
    local = _local(moment)
    if local is None:
        return ""
    form = _system() if locale is None else locale
    date = QDate(local.year, local.month, local.day)
    if _wants_the_looks_date(form):
        return _shown(form.toString(date, _AMERICAN_DATE))
    return _shown(form.toString(date, _SHORT))


def clock(
    moment: datetime | float | str,
    *,
    seconds: bool = False,
    locale: QLocale | None = None,
) -> str:
    """The time of day: ``2:05 PM`` or ``14:05``; ``""`` if ``moment`` is unread.

    With ``seconds``, ``2:05:09 PM``: a status line keeps them, because a clock whose
    seconds have stopped is how a person sees that the work has.
    """
    local = _local(moment)
    if local is None:
        return ""
    form = _system() if locale is None else locale
    pattern = _with_seconds(form) if seconds else form.timeFormat(_SHORT)
    return _shown(form.toString(QTime(local.hour, local.minute, local.second), pattern))


def day_and_clock(moment: datetime | float | str, locale: QLocale | None = None) -> str:
    """Both: ``Fri Jan 8, 2027, 2:05 PM``; ``""`` if ``moment`` is unread."""
    date = day(moment, locale)
    return f"{date}, {clock(moment, locale=locale)}" if date else ""


def _system() -> QLocale:
    """The person's own settings. A function of its own so a test can stand in for it."""
    return QLocale.system()


def _local(moment: datetime | float | str) -> datetime | None:
    """``moment`` on this computer's clock, or ``None`` when it is not a time.

    A text with no zone is taken as UTC, because our records are in UTC. One that is
    only a date is that date wherever the person is: moved from UTC to New York it
    would be the day before. A ``datetime`` with no zone is taken as it stands,
    because that is what ``datetime.now()`` gives.
    """
    try:
        if isinstance(moment, str):
            text = moment.strip()
            moment = datetime.fromisoformat(text)
            if moment.tzinfo is None and len(text) > len("2027-01-08"):
                moment = moment.replace(tzinfo=UTC)
        elif not isinstance(moment, datetime):
            moment = datetime.fromtimestamp(moment, UTC)
        return moment if moment.tzinfo is None else moment.astimezone()
    except (ValueError, OverflowError, OSError, TypeError):
        # Not a time, or one past the years 1 to 9999 that a date can hold.
        return None


def _wants_the_looks_date(form: QLocale) -> bool:
    """Is this an American system, or one that names no country (see the top)?

    Asked of the date's own form and the day's own name, never of the language: a
    person can have an English system and German dates, or the reverse.
    """
    if form.dayName(5, _SHORT) != "Fri":
        return False
    short = form.dateFormat(_SHORT)
    return short.startswith("M") or short == QLocale.c().dateFormat(_SHORT)


def _with_seconds(form: QLocale) -> str:
    """The system's own time form with seconds, less the time zone Qt adds to it."""
    # Text in single quotes is words, such as Bulgarian's 'ч'. for "hours": left alone.
    parts = form.timeFormat(_LONG).split("'")
    parts[::2] = [_ZONE.sub("", part) for part in parts[::2]]
    return "'".join(parts)


def _shown(text: str) -> str:
    """``text`` ready to stand inside one of our sentences.

    Qt puts a narrow no-break space before PM. It becomes a plain one, so a line that
    is copied, searched or compared holds the characters a person would type.

    A time in Arabic letters at the start of an English sentence turned the whole
    sentence round (seen in a ``QLabel``, PySide6 6.11): Qt takes the direction from
    the first letter that has one. Two invisible things stop that. The pair around the
    time (Unicode's *isolate*) keeps the turn inside it, and the left-to-right mark in
    front settles the sentence's own direction. The pair alone is enough for a plain
    label but not for one whose text can be selected, as the rip's status is: Qt lays
    that one out with other code, which reads straight through the pair.
    """
    text = text.replace("\u202f", " ").replace("\u00a0", " ")
    turns = any(unicodedata.bidirectional(char) in _RIGHT_TO_LEFT for char in text)
    return f"\u200e\u2068{text}\u2069" if turns else text
