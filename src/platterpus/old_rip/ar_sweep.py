# SPDX-License-Identifier: GPL-3.0-only
"""AccurateRip checksums of every track at every offset, from ONE pass over the disc.

**Why** (TASKS R204, Check an old rip). A rip made with the wrong read offset has
every sample shifted by the same amount, so its AccurateRip checksums match
nothing at the offset it was made at, and match the database when the audio is
read N samples earlier or later. Finding N means measuring each track's checksum
at every shift AccurateRip allows: ±2939 samples (``5 × 588 − 1``, the guard band
``accuraterip_crc.py`` keeps at each end of the disc). Hashing the disc 5,879
times would take hours; this takes one pass.

**How.** AccurateRip v1 of a track is ``Σ m · W[m]`` modulo 2**32: each stereo
frame read as one 32-bit word ``W``, times its 1-based place ``m`` in the track
(``accuraterip_crc.py`` says it in full). That is LINEAR in modulo-2**32
arithmetic, so with two running sums over the whole disc,

    P0(x) = Σ_{j<x} W[j]        P1(x) = Σ_{j<x} j · W[j]       (j from 0),

the track's v1 when its window starts at disc frame ``a`` (counting multipliers
``f`` to ``l``, the guard band's range) is

    v1 = (P1(a+l) − P1(a+f−1)) − (a−1) · (P0(a+l) − P0(a+f−1))   (mod 2**32).

So each offset costs four values read off the two running sums. The sweep's
v1 equals the exact v1 at every offset: ``tests/test_old_rip_ar.py`` holds the
two equal on generated PCM, against ``accuraterip_crcs`` of the shifted audio.

**v2, which is not linear, is NARROWED here and confirmed exactly later.** v2
adds each 64-bit product's high half. Write ``S = Σ m·W`` (the same formula
modulo 2**64 gives it), ``Σlo`` for the sum of the products' low halves and ``q``
for ``Σlo`` divided by 2**32, rounded down (how often the low halves carried).
Then ``v2 = v1 + high − q`` modulo 2**32, where ``high = (S − v1) / 2**32``
modulo 2**32 comes straight off ``S``. Only ``q`` is unknown, and it is not
arbitrary: each low half is spread evenly over 0 to 2**32, so ``q`` sits close to
half the frames whose word is not zero (silence adds nothing). So a database
checksum ``D`` implies one ``q``, and :func:`v2_may_be` asks whether it is near
that centre (:data:`V2_BAND_SIGMAS` standard deviations, a band about 4 × 10⁻⁶ of
all values for a five-minute track). A third running sum counts the non-zero
words. Anything the band lets through is then computed exactly
(``old_rip/ar_exact.py``) before anything is claimed: the band only decides
which offsets are worth that, so a disc whose database answer holds only v2
checksums still has its offset found.

**An offset ``o`` reads each track ``o`` frames later in our audio**, the same
sign as CTDB's (``ctdb/sweep.py``): a match at ``+o`` means the database's
pressing begins ``o`` frames into ours, i.e. our rip carries ``o`` extra frames at
the front. numpy, in bounded blocks (one block's arrays are about 40 MB);
imported only after the dependency subsystem said numpy is present. Pure: chunks
in, numbers out; never raises on any bytes.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

from platterpus.accuraterip_crc import AR_GUARD_FRAMES, checked_range

#: The widest shift AccurateRip's guard band allows: 2939 frames either way.
AR_SWEEP_RANGE: Final[int] = AR_GUARD_FRAMES - 1

#: Frames per numpy block.
_BLOCK_FRAMES: Final[int] = 1 << 20
_MASK32: Final[int] = 0xFFFFFFFF
_MASK64: Final[int] = 0xFFFFFFFFFFFFFFFF
#: How wide :func:`v2_may_be`'s band is, in standard deviations of ``q``.
V2_BAND_SIGMAS: Final[float] = 16.0


@dataclass(frozen=True)
class SweepPoint:
    """One track at one offset: v1 exactly, and what narrows v2.

    ``high`` is ``(S − v1) / 2**32`` modulo 2**32 and ``nonzero`` the counted
    frames whose word is not zero (see the module docstring).
    """

    v1: int
    high: int
    nonzero: int


def v2_may_be(point: SweepPoint, crc: int) -> bool:
    """Whether ``crc`` could be this window's v2 (the band; confirm exactly after)."""
    carries = (point.v1 + point.high - crc) & _MASK32
    centre = point.nonzero / 2
    spread = V2_BAND_SIGMAS * math.sqrt(point.nonzero / 12) + 2
    return abs(carries - centre) <= spread


@dataclass(frozen=True)
class TrackWindow:
    """One track's counted words at offset 0: global frames ``[first, stop)``.

    ``start`` is the track's first frame on the disc; multiplier ``m`` covers
    frame ``start + m - 1``. ``first > stop`` (an empty window) for a track
    shorter than its guard band.
    """

    track: int
    start: int
    first: int
    stop: int


def track_windows(
    track_starts: Sequence[int], total_frames: int
) -> tuple[TrackWindow, ...]:
    """Each track's AccurateRip window at offset 0, guard band applied."""
    count = len(track_starts)
    windows: list[TrackWindow] = []
    for index, start in enumerate(track_starts):
        end = track_starts[index + 1] if index + 1 < count else total_frames
        first, last = checked_range(end - start, index + 1, count)
        windows.append(TrackWindow(index + 1, start, start + first - 1, start + last))
    return tuple(windows)


def frames_of(chunks: Iterable[bytes]) -> Iterable[npt.NDArray[np.uint32]]:
    """The chunks as arrays of little-endian 32-bit words, one per stereo frame.

    A chunk that is not whole frames carries its odd bytes into the next, so the
    frames stay aligned however a decoder split its output.
    """
    carry = b""
    for chunk in chunks:
        data = carry + bytes(chunk) if carry else bytes(chunk)
        cut = len(data) - len(data) % 4
        carry = data[cut:]
        if cut:
            yield np.frombuffer(data[:cut], dtype="<u4")


class PrefixSums:
    """``P0(x)``, ``P1(x)`` modulo 2**64 and the non-zero count at each wanted position.

    :meth:`feed` takes the disc's frames as they are decoded, so one decode can
    feed this and :class:`~platterpus.old_rip.ar_exact.ExactPass` together; only
    the wanted values are kept, never the audio. A position past the frames fed
    gets no value (its offsets are then not measured, never measured against
    silence).
    """

    def __init__(self, positions: Iterable[int]) -> None:
        self._wanted: npt.NDArray[np.int64] = np.array(
            sorted({p for p in positions if p >= 0}), dtype=np.int64
        )
        self.values: dict[int, tuple[int, int, int]] = (
            {0: (0, 0, 0)} if self._wanted.size and self._wanted[0] == 0 else {}
        )
        # The running sums are Python ints kept modulo 2**64 by hand: a numpy
        # scalar would wrap the same way but warns on every wrap.
        self._sum0: int = 0
        self._sum1: int = 0
        self._nonzero: int = 0
        #: Frames fed so far.
        self.seen: int = 0

    def feed(self, words: npt.NDArray[np.uint32]) -> None:
        """Fold the next frames of the disc in, in bounded blocks."""
        for offset in range(0, len(words), _BLOCK_FRAMES):
            block = words[offset : offset + _BLOCK_FRAMES].astype(np.uint64)
            low = self.seen
            high = low + len(block)
            index = np.arange(low, high, dtype=np.uint64)
            # uint64 sums wrap modulo 2**64, which keeps every value modulo 2**32
            # exact: 2**32 divides 2**64. (A product j·W is below 2**58.)
            run0 = np.cumsum(block, dtype=np.uint64)
            run1 = np.cumsum(block * index, dtype=np.uint64)
            run2 = np.cumsum(block != 0, dtype=np.int64)
            begin = int(np.searchsorted(self._wanted, low, side="right"))
            end = int(np.searchsorted(self._wanted, high, side="right"))
            here = self._wanted[begin:end]
            picks = here - low - 1
            for x, v0, v1, v2 in zip(
                here.tolist(),
                run0[picks].tolist(),
                run1[picks].tolist(),
                run2[picks].tolist(),
                strict=True,
            ):
                self.values[x] = (
                    (self._sum0 + v0) & _MASK64,
                    (self._sum1 + v1) & _MASK64,
                    self._nonzero + v2,
                )
            self._sum0 = (self._sum0 + int(run0[-1])) & _MASK64
            self._sum1 = (self._sum1 + int(run1[-1])) & _MASK64
            self._nonzero += int(run2[-1])
            self.seen = high


def prefix_sums(
    chunks: Iterable[bytes], positions: Sequence[int]
) -> tuple[dict[int, tuple[int, int, int]], int]:
    """:class:`PrefixSums` over a whole stream: the values and the frames seen."""
    sums = PrefixSums(positions)
    for words in frames_of(chunks):
        sums.feed(words)
    return sums.values, sums.seen


def _offsets(window: TrackWindow, spread: int, total_frames: int) -> list[int]:
    """The offsets in ``±spread`` that keep ``window`` inside the disc."""
    if window.first >= window.stop or spread < 0:
        return []
    return [
        o
        for o in range(-spread, spread + 1)
        if window.first + o >= 0 and window.stop + o <= total_frames
    ]


class OffsetSweep:
    """Each track's :class:`SweepPoint` by offset over ``±spread``, fed in order."""

    def __init__(
        self,
        track_starts: Sequence[int],
        total_frames: int,
        spread: int = AR_SWEEP_RANGE,
    ) -> None:
        windows = track_windows(track_starts, total_frames)
        self._plans: list[tuple[TrackWindow, list[int]]] = [
            (w, _offsets(w, spread, total_frames)) for w in windows
        ]
        self._sums: PrefixSums = PrefixSums(
            position
            for window, offsets in self._plans
            for o in offsets
            for position in (window.first + o, window.stop + o)
        )

    def feed(self, words: npt.NDArray[np.uint32]) -> None:
        self._sums.feed(words)

    @property
    def seen(self) -> int:
        return self._sums.seen

    def result(self) -> tuple[dict[int, SweepPoint], ...]:
        """Per track in disc order, ``{offset: point}``; an unmeasured offset is absent."""
        sums = self._sums.values
        results: list[dict[int, SweepPoint]] = []
        for window, offsets in self._plans:
            by_offset: dict[int, SweepPoint] = {}
            for o in offsets:
                head = sums.get(window.first + o)
                tail = sums.get(window.stop + o)
                if head is None or tail is None:
                    continue
                a_minus_1 = window.start + o - 1
                d0 = (tail[0] - head[0]) & _MASK64
                d1 = (tail[1] - head[1]) & _MASK64
                total = (d1 - a_minus_1 * d0) & _MASK64  # S = Σ m·W, modulo 2**64
                v1 = total & _MASK32
                by_offset[o] = SweepPoint(
                    v1, (total >> 32) & _MASK32, tail[2] - head[2]
                )
            results.append(by_offset)
        return tuple(results)


def sweep_offsets(
    chunks: Iterable[bytes],
    track_starts: Sequence[int],
    total_frames: int,
    spread: int = AR_SWEEP_RANGE,
) -> tuple[tuple[dict[int, SweepPoint], ...], int]:
    """:class:`OffsetSweep` over a whole stream: per-track points by offset, frames seen."""
    sweep = OffsetSweep(track_starts, total_frames, spread)
    for words in frames_of(chunks):
        sweep.feed(words)
    return sweep.result(), sweep.seen
