"""Parse ``metaflac --export-tags-to=-``: every tag in a FLAC, in file order.

TASKS R351 (the owner, 2026-12-12): after the rip, the tag view shows every tag
actually in the file, read back from the file itself, so a tag the encoder
dropped shows as missing. ``MetaflacAdapter.read_tags`` answers a different
question: it folds the tags into a dict, so a key written twice (two ARTIST
values, which FLAC allows and a library shows) loses one. This keeps them all,
in the order the file holds them.

**The format** (metaflac's own export): one ``NAME=value`` comment per line. A
value holding a line break is written as it is, so its second line arrives with
no ``NAME=`` in front; such a line is joined to the comment above it. A second
line that itself contains ``=`` cannot be told from a new comment, and is read as
one; the view shows exactly what was read, so nothing is hidden by that.

It also reads a FLAC's length from ``--show-sample-rate --show-total-samples``
(:func:`parse_stream_seconds`), which the lyrics lookup asks by (TASKS R352).

External output, so the rule for every parser here holds: it NEVER raises, on any
text (``tests/test_parsers_property.py`` holds it with Hypothesis), and it gives
back what it could read.
"""

from __future__ import annotations

import re
from typing import Final

from platterpus.safe_int import int_or_none

#: The most comments kept from one file. A tagged track has a few dozen; this
#: bounds what a corrupt or hostile file can make the view hold.
MAX_TAGS: Final[int] = 4096


def parse_exported_tags(text: str) -> tuple[tuple[str, str], ...]:
    """``(NAME, value)`` for every comment in ``text``, in order. Never raises."""
    tags: list[tuple[str, str]] = []
    for line in str(text).splitlines():
        name, sep, value = line.partition("=")
        if sep and name.strip() and "\x00" not in name:
            if len(tags) >= MAX_TAGS:
                break
            tags.append((name.strip(), value))
        elif tags:
            # A line with no "NAME=": the rest of the value above it.
            last_name, last_value = tags[-1]
            tags[-1] = (last_name, f"{last_value}\n{line}")
    return tuple(tags)


#: A run of digits on a line of its own: ``metaflac --show-sample-rate`` and
#: ``--show-total-samples`` each print one. Bounded, so a corrupt line cannot
#: become a 4301-digit conversion.
_NUMBER_LINE: Final[re.Pattern[str]] = re.compile(r"^\s*(?P<n>\d{1,19})\s*$")


def parse_stream_seconds(text: str) -> float | None:
    """The length in seconds from ``metaflac --show-sample-rate
    --show-total-samples``, or None. Never raises.

    metaflac prints the two numbers on two lines, in the order asked: the sample
    rate, then the total samples (measured with metaflac 1.4.3, 2026-12-16, on a
    generated two-second sample: ``44100`` then ``88200``). Anything else, a
    zero rate, or an unknown total (metaflac prints 0 when the encoder did not
    know it) is None: a length we could not read is never guessed.
    """
    numbers: list[int] = []
    for line in str(text).splitlines():
        match = _NUMBER_LINE.match(line)
        if match:
            value = int_or_none(match.group("n"), field="metaflac stream number")
            if value is not None:
                numbers.append(value)
    if len(numbers) != 2:
        return None
    rate, total = numbers
    if rate <= 0 or total <= 0:
        return None
    return total / rate
