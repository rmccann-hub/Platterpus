# SPDX-License-Identifier: GPL-3.0-only
"""Where on the disc the speed check reads (TASKS R457).

Near the end, because a CD drive turns at one speed and so reads faster the farther out
it is: at the outer edge a drive is at its best, and 4x shows most against it. Far
enough from the end that no read runs out of disc: 20 s at 45x is 900 s of audio. A
shorter disc is read from its start, and one with less than 20 s at 15x is not tried.

Pure; never raises.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus.submit_url_toc import DiscToc

#: How much audio the reads want ahead of them, and the least worth trying.
_WANTED_S: Final[float] = 900.0
_LEAST_S: Final[float] = 300.0
#: cyanrip goes on to the next track when one is stopped, and reads each for a second
#: before it looks at the stop file again, so a long list would only cost time.
_MAX_TRACKS: Final[int] = 12


@dataclass(frozen=True)
class Place:
    """The tracks to read: consecutive ones, and each one's start and length."""

    tracks: tuple[int, ...]
    #: Seconds of audio from the first of these tracks to each one's start.
    starts_s: tuple[float, ...]
    lengths_s: tuple[float, ...]

    def position_s(self, track: int, percent: float) -> float | None:
        """How far into the place ``percent`` of ``track`` is; None when outside it."""
        if track not in self.tracks or not 0.0 <= percent <= 100.0:
            return None
        index = self.tracks.index(track)
        return self.starts_s[index] + self.lengths_s[index] * percent / 100.0


def choose_place(toc: DiscToc | None) -> Place | None:
    """The tracks to read: as near the disc's end as leaves enough audio to read.

    None when there is no track list, or the disc is too short. Never raises.
    """
    if toc is None or not toc.offsets:
        return None
    lengths = [ms / 1000.0 for ms in toc.track_lengths_ms()]
    if min(lengths) <= 0:
        return None
    ahead = 0.0
    first = 0
    for index in range(len(lengths) - 1, -1, -1):
        ahead += lengths[index]
        first = index
        if ahead >= _WANTED_S or len(lengths) - index >= _MAX_TRACKS:
            break
    if ahead < _LEAST_S:
        return None
    chosen = lengths[first:]
    starts = [sum(chosen[:n]) for n in range(len(chosen))]
    return Place(
        tuple(toc.first_track + first + n for n in range(len(chosen))),
        tuple(starts),
        tuple(chosen),
    )
