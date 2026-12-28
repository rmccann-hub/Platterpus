# SPDX-License-Identifier: GPL-3.0-only
"""A disc's PCM for the CTDB check, track by track, with the next tracks decoded meanwhile.

The check reads the audio in order and holds one track at a time (#39: the whole disc
at once spiked at 1.5 GB). Decoding was therefore one track at a time too, and on the
self-made 50-minute disc of TASKS R512 the check spent nine tenths of its time waiting
for ``flac`` with the other cores idle. Now the next tracks are decoded while one is
read (``adapters/made_ahead.py``), and what they may hold is bounded in bytes, not in
tracks: three four-minute tracks are small, three half-hour ones are not.

The bytes, their order, and which failure is reported are what they were: a track that
does not decode is raised when its turn comes, after every track before it was read.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import Final

from platterpus.adapters.made_ahead import made_ahead
from platterpus.ctdb.crc import BYTES_PER_SAMPLE_FRAME
from platterpus.ctdb.sweep import disc_frames
from platterpus.ctdb.toc import DiscToc

#: The most decoded audio held at once: about 25 minutes of it, so five average
#: tracks, which is the most :data:`at_once.MOST_AT_ONCE` can use (four being
#: decoded, one being read). A longer track is decoded alone, as it always was. A
#: track takes up to twice its size for the moment its pieces are joined.
MOST_PCM_BYTES: Final[int] = 256 * 1024 * 1024


def track_bytes(toc: DiscToc, tracks: int) -> list[int]:
    """The size of each track's PCM, from the TOC made from the same files.

    A TOC of another number of tracks does not say, so each then counts as the
    whole allowance, which decodes one at a time.
    """
    starts, end = disc_frames(toc)
    if len(starts) != tracks:
        return [MOST_PCM_BYTES] * tracks
    ends = [*starts[1:], end]
    return [
        max(0, stop - start) * BYTES_PER_SAMPLE_FRAME
        for start, stop in zip(starts, ends, strict=True)
    ]


def disc_pcm(
    flac_paths: Sequence[Path],
    decoder: Callable[[Path], bytes],
    toc: DiscToc,
    pcm_chunks: Callable[[], Iterable[bytes]] | None = None,
) -> AbstractContextManager[Iterable[bytes]]:
    """One pass over the disc's audio, for a ``with``; nothing is decoded until it is read.

    ``decoder`` is called from several threads. ``pcm_chunks`` is a caller's own pass
    (one whole-disc file, TASKS R204), handed back as it is. Leaving the ``with``
    ends the decoding, so no ``flac`` of ours still reads the album after it.
    """
    if pcm_chunks is not None:
        return nullcontext(pcm_chunks())
    sizes = track_bytes(toc, len(flac_paths))
    return made_ahead(
        lambda track: decoder(Path(track[0])),
        list(zip(flac_paths, sizes, strict=True)),
        size=lambda track: track[1],
        most=MOST_PCM_BYTES,
    )


__all__ = ["MOST_PCM_BYTES", "disc_pcm", "track_bytes"]
