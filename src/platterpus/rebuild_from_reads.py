# SPDX-License-Identifier: GPL-3.0-only
"""Put one right track together from several reads that were each wrong somewhere.

**Why.** On a hard disc every read of a track can be wrong, and still each part of
it be read right by one of them. The owner's twelve reads of one track, all wrong,
differed in three seconds only; those seconds make 16 mixes, and exactly one of the
16 has the checksum AccurateRip confirms (TASKS R448). A majority vote chose a wrong
one, so nothing here is chosen by how often it was read.

**What decides: AccurateRip, by both of its checksums.** A mix is taken only when its
v1 AND its v2 are in the database's answer for this track: 64 bits, where one of the
two alone is 32. Every sample of a mix came from the drive; none is made up.

**When it says no although a mix matches.** When two mixes match, AccurateRip cannot
say which is right, and neither is kept. That happens where it does not look (the first
and last five sectors of a disc), and it can happen anywhere: both numbers are plain
sums of *sample times place*, so faults that mirror each other cancel out. Three equal
and opposite ones a second apart do, as a property test here found by itself. And a
track whose v1 and v2 are one number has one witness and not two.

**How it stays quick.** Both checksums are sums over the frames, so each second's own
share is worked out once for each way it was read, and a mix is a sum of shares: no
audio is touched again until one is found. The number of mixes is the product of how
many ways each second was read, so it is capped, and a track past the cap is said to
be past it, never half searched in silence.

Pure and Qt-free: PCM in, an answer or its reason out. numpy, so its callers ask the
dependency registry first, as the CTDB repair does.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from math import prod
from typing import Final

import numpy as np
import numpy.typing as npt

from platterpus.accuraterip_crc import AccurateRipCrcs, checked_range
from platterpus.rebuilt_track import RebuiltFrom, RebuiltSecond

#: Frames in one second of CD audio: the length the ripper's per-second checksums use,
#: so the seconds named here are the seconds its log names.
SECOND_FRAMES: Final[int] = 44_100

#: The most mixes one track is searched for: twenty seconds read two ways each.
MAX_MIXES: Final[int] = 1 << 20

_FRAME_BYTES: Final[int] = 4
_SECOND_BYTES: Final[int] = SECOND_FRAMES * _FRAME_BYTES
_MASK: Final[int] = 0xFFFFFFFF
_LOW32: Final[np.uint64] = np.uint64(_MASK)
_SHIFT32: Final[np.uint64] = np.uint64(32)


@dataclass(frozen=True)
class RebuiltTrack:
    """The one mix AccurateRip confirms, by v1 and by v2, and where it came from."""

    pcm: bytes = field(repr=False)
    crcs: AccurateRipCrcs
    source: RebuiltFrom


@dataclass(frozen=True)
class NotRebuilt:
    """Why there is none, in words for the log. ``mixes`` is how many there were."""

    reason: str
    reads: int = 0
    mixes: int = 0


@dataclass
class _Way:
    """One way a second was read: its audio, its share of the sums, who read it."""

    pcm: bytes
    low: int
    high: int
    reads: list[str]


class ReadPool:
    """The reads of one track so far. Only the seconds that differ are kept twice."""

    def __init__(self, track: int, total_tracks: int) -> None:
        self._track: int = track
        self._total: int = total_tracks
        self._base: bytes = b""
        self._names: list[str] = []
        #: Every disputed second, by its number; the first way is the first read's.
        self._ways: dict[int, list[_Way]] = {}

    @property
    def reads(self) -> int:
        return len(self._names)

    @property
    def mixes(self) -> int:
        """How many tracks the reads make; 1 when they all agree, 0 with none."""
        return prod(len(w) for w in self._ways.values()) if self._names else 0

    def add(self, name: str, pcm: bytes) -> str | None:
        """Take one read of the track in; the reason when it cannot be compared."""
        if not 1 <= self._track <= self._total:
            return f"track {self._track} is not on this disc"
        if not pcm or len(pcm) % _FRAME_BYTES:
            return f"{name} is not whole stereo frames"
        if not self._names:
            self._base = bytes(pcm)
            self._names.append(name)
            return None
        if len(pcm) != len(self._base):
            return (
                f"{name} is {len(pcm):,} bytes long where the first read is "
                f"{len(self._base):,}"
            )
        before = list(self._names)
        for second in _seconds_that_differ(self._base, pcm):
            self._ways.setdefault(
                second, [self._way(second, self._part(self._base, second), before)]
            )
        for second, ways in self._ways.items():
            part = self._part(pcm, second)
            known = next((w for w in ways if w.pcm == part), None)
            if known is None:
                ways.append(self._way(second, part, [name]))
            else:
                known.reads.append(name)
        self._names.append(name)
        return None

    def find(self, database: Collection[int]) -> RebuiltTrack | NotRebuilt:
        """The one mix whose v1 and v2 are both in ``database``, this track's CRCs."""
        reads, mixes = self.reads, self.mixes
        if not reads:
            return NotRebuilt("there is no read of the track to use")
        if not database:
            return NotRebuilt(
                "AccurateRip has no checksum for this track", reads, mixes
            )
        if mixes > MAX_MIXES:
            return NotRebuilt(
                f"the {reads} reads make {mixes:,} mixes, more than the "
                f"{MAX_MIXES:,} that are tried",
                reads,
                mixes,
            )
        seconds = sorted(self._ways)
        low, high = self._agreed()
        lows: npt.NDArray[np.uint64] = np.array([low], dtype=np.uint64)
        highs: npt.NDArray[np.uint64] = np.array([high], dtype=np.uint64)
        for second in seconds:
            ways = self._ways[second]
            lows = np.add.outer(
                lows, np.array([w.low for w in ways], dtype=np.uint64)
            ).ravel()
            highs = np.add.outer(
                highs, np.array([w.high for w in ways], dtype=np.uint64)
            ).ravel()
        v1 = lows & _LOW32
        v2 = (lows + highs) & _LOW32
        known = np.array(sorted(set(database)), dtype=np.uint64)
        hits = np.flatnonzero(np.isin(v1, known) & np.isin(v2, known))
        if hits.size != 1:
            return NotRebuilt(_why_none(int(hits.size), reads, mixes), reads, mixes)
        found = int(hits[0])
        crcs = AccurateRipCrcs(v1=int(v1[found]), v2=int(v2[found]))
        if crcs.v1 == crcs.v2:
            return NotRebuilt(
                "the mix that matches has one number for both AccurateRip checksums, "
                "so there is one witness and not two",
                reads,
                mixes,
            )
        return self._put_together(seconds, found, crcs)

    def _put_together(
        self, seconds: list[int], found: int, crcs: AccurateRipCrcs
    ) -> RebuiltTrack:
        """The audio of mix number ``found``, and where each second of it came from."""
        audio = bytearray(self._base)
        sources: list[RebuiltSecond] = []
        # The last second varies fastest in the sums above, so it is read off first.
        for second in reversed(seconds):
            ways = self._ways[second]
            found, place = divmod(found, len(ways))
            way = ways[place]
            start = second * _SECOND_BYTES
            audio[start : start + len(way.pcm)] = way.pcm
            sources.append(RebuiltSecond(second, len(ways), tuple(way.reads)))
        return RebuiltTrack(
            pcm=bytes(audio),
            crcs=crcs,
            source=RebuiltFrom(self.reads, self.mixes, tuple(reversed(sources))),
        )

    def _agreed(self) -> tuple[int, int]:
        """The sums over every second all the reads agree on."""
        low = high = 0
        for second in range(-(-len(self._base) // _SECOND_BYTES)):
            if second not in self._ways:
                share = self._share(second, self._part(self._base, second))
                low, high = low + share[0], high + share[1]
        return low & _MASK, high & _MASK

    @staticmethod
    def _part(pcm: bytes, second: int) -> bytes:
        return bytes(pcm[second * _SECOND_BYTES : (second + 1) * _SECOND_BYTES])

    def _way(self, second: int, part: bytes, reads: list[str]) -> _Way:
        low, high = self._share(second, part)
        return _Way(part, low, high, list(reads))

    def _share(self, second: int, part: bytes) -> tuple[int, int]:
        """One second's own part of the two sums (``accuraterip_crc``'s products)."""
        frames = len(self._base) // _FRAME_BYTES
        first, last = checked_range(frames, self._track, self._total)
        words = np.frombuffer(part, dtype="<u4").astype(np.uint64)
        start = second * SECOND_FRAMES + 1  # the first frame's multiplier, from 1
        multipliers = np.arange(start, start + words.size, dtype=np.uint64)
        counted = (multipliers >= first) & (multipliers <= last)
        products = words[counted] * multipliers[counted]
        return (
            int(np.sum(products & _LOW32, dtype=np.uint64)) & _MASK,
            int(np.sum(products >> _SHIFT32, dtype=np.uint64)) & _MASK,
        )


def _seconds_that_differ(one: bytes, other: bytes) -> list[int]:
    """The seconds, counted from 0, in which two reads of one length differ."""
    a = np.frombuffer(one, dtype="<u4")
    b = np.frombuffer(other, dtype="<u4")
    return [int(s) for s in np.unique(np.flatnonzero(a != b) // SECOND_FRAMES)]


def _why_none(hits: int, reads: int, mixes: int) -> str:
    if hits > 1:
        return (
            f"{hits} of the {mixes:,} mixes match, so AccurateRip cannot say which of "
            "them is right"
        )
    if mixes == 1:
        same = "the one read" if reads == 1 else f"the {reads} reads agree and"
        return f"{same} {'is' if reads == 1 else 'are'} not in AccurateRip's database"
    return (
        f"none of the {mixes:,} mixes of the {reads} reads has both of AccurateRip's "
        "checksums"
    )
