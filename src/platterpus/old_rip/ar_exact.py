# SPDX-License-Identifier: GPL-3.0-only
"""AccurateRip v1 AND v2 of every track at a few chosen offsets, in one pass.

The companion of ``old_rip/ar_sweep.py``. The sweep measures v1 at every offset
cheaply because v1 is linear; v2 (v1 plus the sum of each 64-bit product's HIGH
32 bits) is not, so it is computed the direct way, from the words themselves, at
the offsets that matter: offset 0 (the rip as it is) and any offset the sweep or
CTDB pointed to. Same arithmetic as ``accuraterip_crc.accuraterip_crcs``, applied
to a window of the whole disc's PCM instead of one track's file, so a track read
``o`` frames later takes its words across the boundary into the next (or the
previous) track, which is what a rip shifted by ``o`` actually holds.

At offset 0 the result equals ``accuraterip_crcs`` of the track's own PCM; at any
offset it equals ``accuraterip_crcs`` of the audio shifted by hand
(``tests/test_old_rip_ar.py``, both directions). numpy, in bounded blocks; pure;
never raises on any bytes. A window that reaches past the audio that arrived has
no value (``None``), never a value computed over audio that was not read.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from platterpus.accuraterip_crc import AccurateRipCrcs
from platterpus.old_rip.ar_sweep import TrackWindow, frames_of, track_windows

_LOW32: np.uint64 = np.uint64(0xFFFFFFFF)
_SHIFT32: np.uint64 = np.uint64(32)
_BLOCK_FRAMES: int = 1 << 20


@dataclass
class _Running:
    """One (track, offset) window's two running sums while the disc streams past."""

    window: TrackWindow
    offset: int
    low: int = 0
    high: int = 0
    counted: int = 0  # frames of the window seen so far

    @property
    def first(self) -> int:
        return self.window.first + self.offset

    @property
    def stop(self) -> int:
        return self.window.stop + self.offset


class ExactPass:
    """v1 and v2 of every track at each of ``offsets``, fed the disc in order."""

    def __init__(
        self, track_starts: Sequence[int], total_frames: int, offsets: Sequence[int]
    ) -> None:
        self._runs: list[_Running] = [
            _Running(window, offset)
            for window in track_windows(track_starts, total_frames)
            for offset in sorted(set(offsets))
        ]
        self._live: list[_Running] = [
            r for r in self._runs if 0 <= r.first < r.stop <= total_frames
        ]
        # By identity: two runs may hold equal fields.
        self._live_ids: set[int] = {id(run) for run in self._live}
        self.seen: int = 0

    def feed(self, words: npt.NDArray[np.uint32]) -> None:
        """Fold the next frames in: each window takes the part of them it covers."""
        for start in range(0, len(words), _BLOCK_FRAMES):
            block = words[start : start + _BLOCK_FRAMES]
            low = self.seen
            high = low + len(block)
            for run in self._live:
                begin = max(run.first, low)
                end = min(run.stop, high)
                if begin >= end:
                    continue
                piece = block[begin - low : end - low].astype(np.uint64)
                # Multiplier m covers frame (track start + offset + m - 1).
                a = run.window.start + run.offset
                multipliers = np.arange(begin - a + 1, end - a + 1, dtype=np.uint64)
                products = piece * multipliers
                run.low += int(np.sum(products & _LOW32, dtype=np.uint64))
                run.high += int(np.sum(products >> _SHIFT32, dtype=np.uint64))
                run.counted += end - begin
            self.seen = high

    def result(self) -> dict[tuple[int, int], AccurateRipCrcs | None]:
        """``{(track, offset): checksums}``; ``None`` where the window was not whole."""
        results: dict[tuple[int, int], AccurateRipCrcs | None] = {}
        for run in self._runs:
            key = (run.window.track, run.offset)
            if id(run) not in self._live_ids or run.counted != run.stop - run.first:
                results[key] = None
                continue
            v1 = run.low & 0xFFFFFFFF
            results[key] = AccurateRipCrcs(v1=v1, v2=(v1 + run.high) & 0xFFFFFFFF)
        return results


def exact_crcs(
    chunks: Iterable[bytes],
    track_starts: Sequence[int],
    total_frames: int,
    offsets: Sequence[int],
) -> dict[tuple[int, int], AccurateRipCrcs | None]:
    """:class:`ExactPass` over a whole stream.

    ``None`` for a window that lies outside the disc at that offset, or that the
    audio which arrived did not cover.
    """
    exact = ExactPass(track_starts, total_frames, offsets)
    for words in frames_of(chunks):
        exact.feed(words)
    return exact.result()
