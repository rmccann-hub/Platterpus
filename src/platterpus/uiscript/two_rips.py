# SPDX-License-Identifier: GPL-3.0-only
"""Do two rips of one track hold the same sound, and where not? (TASKS R530)

**Why.** From the fork's `.43` a CD frame the reading library gave no audio for is read
once more, alone, and the log says how many came back: ``Filled in: 10 frames read
without paranoia: 9 used, unverified; 1 not filled``. *Unverified* is meant: each was
read once. Nothing in one rip can say whether such a frame is right, and on a damaged
track no database matches, so nothing else says it either. A second rip can say whether
the drive gave the same sound twice (the fork's round 49 lap 1 S60).

**What it can and cannot show.** Two rips that agree are two reads that agree: a drive
can give the same wrong sound twice, so this is never called right. Two that differ say
that one of them, or both, is wrong there, and where.

A frame is 1/75 of a second, 2,352 bytes. Frames are counted from the start of the
track's file, which is where the read offset puts it.

Qt-free. :func:`read_two` decodes files, so it runs off the window's thread; the rest is
pure. Nothing here raises.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from platterpus.ctdb.decode import DecoderUnavailable
from platterpus.filled_in import FilledIn
from platterpus.parsers.rip_log import RipLog, TrackResult

log = logging.getLogger(__name__)

COMPARE_VERB: Final[str] = "compare-rips"

#: One CD frame of sound: 588 samples of two 16-bit channels.
FRAME_BYTES: Final[int] = 2352

#: How many runs of differing frames are named; the rest are counted.
_RUNS_NAMED: Final[int] = 12


@dataclass(frozen=True)
class Difference:
    """Two files' sound, frame by frame."""

    #: Frames in both files.
    frames: int
    #: The frames that differ, in order, from 0.
    differing: tuple[int, ...]
    #: Of those, the ones that are silence in the first file only, and in the second.
    silent_first: int = 0
    silent_second: int = 0
    #: Bytes by which the second file is longer than the first.
    longer_by: int = 0


def difference(first: bytes, second: bytes) -> Difference:
    """Which frames of two decoded files differ. Pure; a cut-off last frame counts."""
    shared = min(len(first), len(second))
    frames = -(-shared // FRAME_BYTES)
    differing: list[int] = []
    silent = [0, 0]
    if first[:shared] != second[:shared]:
        for frame in range(frames):
            at = slice(frame * FRAME_BYTES, min((frame + 1) * FRAME_BYTES, shared))
            pair = first[at], second[at]
            if pair[0] == pair[1]:
                continue
            differing.append(frame)
            for side, sound in enumerate(pair):
                silent[side] += not any(sound)
    return Difference(
        frames=frames,
        differing=tuple(differing),
        silent_first=silent[0],
        silent_second=silent[1],
        longer_by=len(second) - len(first),
    )


def runs(frames: Sequence[int]) -> list[tuple[int, int]]:
    """Rising frame numbers as runs, each ``(first, last)``."""
    found: list[tuple[int, int]] = []
    for frame in frames:
        if found and frame == found[-1][1] + 1:
            found[-1] = (found[-1][0], frame)
        else:
            found.append((frame, frame))
    return found


def _places(frames: Sequence[int]) -> str:
    """The differing frames as words, the first runs by number and the rest counted."""
    spans = runs(frames)
    said = ", ".join(
        f"{first:,}" if first == last else f"{first:,} to {last:,}"
        for first, last in spans[:_RUNS_NAMED]
    )
    left = len(spans) - _RUNS_NAMED
    return said + (f" and {left:,} more place(s)" if left > 0 else "")


def describe(found: Difference) -> str:
    """What the comparison shows, in a sentence or two."""
    if not found.frames:
        return "one of the two files holds no sound, so nothing was compared"
    if not found.differing:
        said = f"all {found.frames:,} frames are the same in both rips"
    else:
        said = (
            f"{len(found.differing):,} of {found.frames:,} frames differ: "
            f"{_places(found.differing)}"
        )
        silent = [
            f"{count:,} of them silence in the {which} rip only"
            for count, which in (
                (found.silent_first, "first"),
                (found.silent_second, "second"),
            )
            if count
        ]
        said += "".join(f"; {words}" for words in silent)
    if found.longer_by:
        which = "second" if found.longer_by > 0 else "first"
        said += f"; the {which} file is {abs(found.longer_by) // 4:,} samples longer"
    return said


def filled_words(filled: FilledIn | None) -> str:
    """A track's ``Filled in:`` numbers, for one of the two rips."""
    if filled is None:
        return "no Filled in: line"
    return (
        f"{filled.frames:,} frame(s) read once more, {filled.used:,} used, "
        f"{filled.not_filled:,} not filled"
    )


def _sound(
    track: TrackResult, folder: Path, decode: Callable[[Path], bytes]
) -> tuple[bytes | None, str]:
    """``(the file's sound, "")`` or ``(None, why not)``. Blocking: decodes."""
    # The log names the path the ripper wrote, inside its container: only the file's
    # own name is taken from it.
    name = PurePosixPath(track.filename.strip()).name
    if not name:
        return None, "its log names no file for it"
    try:
        return decode(folder / name), ""
    except (DecoderUnavailable, OSError, RuntimeError) as exc:
        log.warning("%s could not be decoded for the comparison: %s", name, exc)
        return None, f"its file could not be decoded ({exc})"


def read_two(
    first: tuple[RipLog, Path],
    second: tuple[RipLog, Path],
    decode: Callable[[Path], bytes],
) -> tuple[bool, str]:
    """``(was anything compared, the words)`` for two rips, each a log and its folder.

    Every track both logs list is decoded from both folders and compared, one track's
    sound in memory at a time. Blocking.
    """
    others = {track.number: track for track in second[0].tracks}
    lines: list[str] = []
    compared = False
    for track in first[0].tracks:
        other = others.get(track.number)
        if other is None:
            continue
        said = ""
        sounds: list[bytes] = []
        for which, (one, folder) in (
            ("first", (track, first[1])),
            ("second", (other, second[1])),
        ):
            sound, why = _sound(one, folder, decode)
            if sound is None:
                said = f"not compared, for the {which} rip: {why}"
                break
            sounds.append(sound)
        if not said:
            found = difference(sounds[0], sounds[1])
            compared = compared or bool(found.frames)
            said = describe(found)
        lines.append(
            f"track {track.number}: {said}. First rip: {filled_words(track.filled_in)}; "
            f"second rip: {filled_words(other.filled_in)}"
        )
    if not lines:
        return False, "the two logs list no track in common, so nothing was compared"
    return compared, "; ".join(lines)
