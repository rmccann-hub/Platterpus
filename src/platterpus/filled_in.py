# SPDX-License-Identifier: GPL-3.0-only
"""Frames of a track that cyanrip read once more, alone (the fork's `.43`, its US-97).

One unreadable spot on a disc used to take good audio into silence with it: the
library cyanrip reads through (libcdio-paranoia) asks for many frames at once and
fills a whole failed read with zeros. From `.43` cyanrip reads each such frame again
by itself, and says per track what came of it, in the block that says where the
track lies (`cyanrip@af55cdef:src/cyanrip_log.c:996`)::

        Filled in:   10 frames read without paranoia: 9 used, unverified; 1 not filled

A frame is 1/75 of a second. Three numbers, and what each one says:

* **frames**: how many the library gave no audio for.
* **used**: how many of them came back and are in the file. *Unverified* is the
  fork's word and is meant: each was read once, and nothing compared it with a
  second read. Only a database match of the whole track proves them.
* **not filled**: how many still have silence in them, because the read failed
  again, or did not fit the audio around it. **Not the same as a silent frame**: such
  a frame can hold audio in part, so nothing here may call it silent.

A track without the line is a track where nothing was filled in, or an earlier
build's: *not stated*, never a zero.

Pure, Qt-free, and it imports nothing from the parser, so the parser and
:mod:`platterpus.report_types` take their shapes from here without a cycle.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, TypedDict

#: The line, indented as everything in a track's block is. Every number is bounded,
#: as in every pattern of ours that reads another program's words.
FILLED_IN_LINE: Final[re.Pattern[str]] = re.compile(
    r"^\s{1,8}Filled in:\s{1,12}(?P<frames>\d{1,9}) frames? read without paranoia: "
    r"(?P<used>\d{1,9}) used, unverified; (?P<left>\d{1,9}) not filled\s{0,8}$"
)

#: The issue's code in the report.
FILLED_IN_CODE: Final[str] = "frames_filled_in"

#: What can confirm the sound of a whole track, and what is then said of the frames.
CONFIRMED_BY: Final[dict[str, str]] = {
    "accuraterip": "AccurateRip confirms the whole track, so its sound is right",
    "ctdb": "CTDB confirms the whole track, so its sound is right",
    "ctdb_repair": (
        "The track was then repaired from CTDB, so the file holds CTDB's sound"
    ),
}


@dataclass(frozen=True)
class FilledIn:
    """What came of the frames of one track that were read once more, alone."""

    #: Frames the library gave no audio for.
    frames: int
    #: Of those, the ones that came back and are in the file. Nothing checked them.
    used: int
    #: Of those, the ones that still have silence in them, whole or in part.
    not_filled: int


def read_filled_in(line: str) -> FilledIn | None:
    """The line's three numbers, or ``None``. Never raises.

    ``None`` also where the numbers cannot be true together (the two parts are not
    the whole, or nothing was read): then it is not a line we have read right, and
    the caller says so in the log and records nothing.
    """
    match = FILLED_IN_LINE.match(line)
    if match is None:
        return None
    frames, used, left = (int(match.group(k)) for k in ("frames", "used", "left"))
    if frames < 1 or used + left != frames:
        return None
    return FilledIn(frames=frames, used=used, not_filled=left)


class FilledInBlock(TypedDict):
    """A track's ``filled_in`` in the report (schema v62)."""

    #: Frames the library gave no audio for: ``used`` and ``not_filled`` together.
    frames: int
    #: Of those, read once more and in the file. Nothing checked them.
    used: int
    #: Of those, still with silence in them, whole or in part.
    not_filled: int


def report_block(filled: FilledIn | None) -> FilledInBlock | None:
    """The track's ``filled_in`` in the report; ``None`` where the log had no line."""
    if filled is None:
        return None
    return {
        "frames": filled.frames,
        "used": filled.used,
        "not_filled": filled.not_filled,
    }


def finding(
    number: object, block: object, *, confirmed_by: str | None = None
) -> str | None:
    """The report's sentence about one track, or ``None`` where there is none to say.

    ``block`` is the track's ``filled_in`` as the report holds it, read as anything
    from a file is: a shape we do not know gives ``None``. ``confirmed_by`` names what
    confirms the sound of the whole track (:data:`CONFIRMED_BY`), or is ``None``. That
    settles what was read only once, and the sentence then says so in place of a doubt
    that is no longer there.
    """
    if not isinstance(block, dict):
        return None
    used, left = block.get("used"), block.get("not_filled")
    # `bool` is an `int` in Python, and `True` frames is no count.
    if type(used) is not int or type(left) is not int or used < 0 or left < 0:
        return None
    if used + left < 1:
        return None
    total = used + left
    said = (
        f"track {number}: {total} "
        f"{'frame (1/75 of a second)' if total == 1 else 'frames (1/75 of a second each)'}"
        " came back empty, so cyanrip read "
        f"{'it' if total == 1 else 'each of them'} once more by itself. It used {used}"
    )
    said += f"; {left} could not be filled in and may hold silence." if left else "."
    if confirmed_by in CONFIRMED_BY:
        return f"{said} {CONFIRMED_BY[confirmed_by]}"
    if used:
        return (
            f"{said} What it used was read only once, so only a database match of "
            "the whole track proves it"
        )
    return said
