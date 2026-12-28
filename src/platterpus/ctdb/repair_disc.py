# SPDX-License-Identifier: GPL-3.0-only
"""The measuring steps a CTDB repair and its forecast share (TASKS R43, R468).

``ctdb/repair.py`` repairs the files; ``ctdb/repair_first.py`` works out, before
a track is read again and again, whether that repair would succeed. Both must
measure the disc the same way, or a forecast could promise what the repair then
refuses, so the steps live here once: decode one track, put together the disc as
it would be after the repair, and compute a track's AccurateRip checksums.

Blocking (every step decodes): never on the GUI thread (Critical rule 9).
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path

from platterpus.ctdb import decode
from platterpus.ctdb.repair_apply import unchanged_reason
from platterpus.ctdb.repair_types import RepairPlan

PcmDecoder = Callable[[Path], bytes]

_DECODE_ERRORS = (
    decode.DecoderUnavailable,
    OSError,
    RuntimeError,
    subprocess.TimeoutExpired,
)


class RepairStopped(Exception):
    """A guard said no; carries the sentence and whether it was a failure.

    Raised and caught inside the repair and the forecast; it never leaves them.
    """

    def __init__(self, reason: str, *, failure: bool = False) -> None:
        super().__init__(reason)
        self.reason: str = reason
        self.failure: bool = failure


def decode_track(decoder: PcmDecoder, path: Path) -> bytes:
    """One track's audio, or :class:`RepairStopped` with the decoder's own words."""
    try:
        return decoder(path)
    except _DECODE_ERRORS as exc:
        raise RepairStopped(
            f"could not decode {path.name}: {exc}", failure=True
        ) from exc


def rebuilt_disc(
    plan: RepairPlan,
    paths: Sequence[Path],
    decoder: PcmDecoder,
    repaired: Mapping[int, bytes],
) -> Iterator[bytes]:
    """The disc as it will be: repaired tracks from memory, the rest re-read and checked."""
    for number, path in enumerate(paths, start=1):
        if number in repaired:
            yield repaired[number]
            continue
        pcm = decode_track(decoder, path)
        problem = unchanged_reason(pcm, number, plan)
        if problem:
            raise RepairStopped(problem)
        yield pcm


def accuraterip_witness(
    pcm: bytes, track: int, total: int
) -> tuple[int | None, int | None]:
    """The track's AccurateRip v1 and v2, or ``(None, None)`` when not computed."""
    from platterpus.accuraterip_crc import accuraterip_crcs  # numpy, probed first

    crcs = accuraterip_crcs(pcm, track, total)
    return (None, None) if crcs is None else (crcs.v1, crcs.v2)


__all__ = [
    "PcmDecoder",
    "RepairStopped",
    "accuraterip_witness",
    "decode_track",
    "rebuilt_disc",
]
