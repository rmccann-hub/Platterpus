# SPDX-License-Identifier: GPL-3.0-only
"""The disc an old rip's files make: its TOC, each track's start, and what to decode.

:func:`old_rip.folder.plan_folder` decides which files hold the disc and where
each track starts within its file; this turns that, plus each file's length in
samples (``metaflac --show-total-samples``, read by the check off the GUI
thread), into the numbers both databases key on:

* each track's **start**, in stereo samples ("frames") from track 1's start:
  the length of every earlier file plus the track's ``INDEX 01`` in its own file;
* the **total** length, the sum of the files;
* the **TOC** (``ctdb.toc.DiscToc``): those starts and the lead-out in sectors,
  with the 150-sector lead-in added, as CTDB and AccurateRip key a disc;
* the **segments** to decode, in disc order: one per file, except that a file
  holding several tracks (a whole-disc image) is split at each track's start,
  so no more than one track's PCM is in memory at a time (the CTDB verify's
  memory rule, ``ctdb/verify.py`` #39).

**Validated here, as the second half of the input check** (``CLAUDE.md``: validate
every input). A file whose length is not a whole number of CD sectors (588
samples) did not come off a CD unedited, so neither database can hold it, and it
is refused by name; so is a cue whose track starts do not run forward. Pure;
never raises: every refusal is a sentence.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from platterpus.ctdb.toc import LEAD_IN_SECTORS, SAMPLES_PER_SECTOR, DiscToc
from platterpus.old_rip.folder import FolderPlan


@dataclass(frozen=True)
class Segment:
    """Samples ``[skip, until)`` of the file at ``file_index``: one decode."""

    file_index: int
    skip: int
    until: int

    @property
    def frames(self) -> int:
        return self.until - self.skip


@dataclass(frozen=True)
class DiscGeometry:
    """The disc as the files hold it. Every position is in frames from track 1."""

    toc: DiscToc
    track_starts: tuple[int, ...]
    total_frames: int
    segments: tuple[Segment, ...]
    file_frames: tuple[int, ...]

    @property
    def track_count(self) -> int:
        return len(self.track_starts)

    def track_frames(self, track: int) -> int:
        """Track ``track``'s length (1-based): to the next start, or the end."""
        index = track - 1
        end = (
            self.track_starts[index + 1]
            if index + 1 < len(self.track_starts)
            else self.total_frames
        )
        return end - self.track_starts[index]


def _segments(starts: Sequence[int], file_frames: Sequence[int]) -> tuple[Segment, ...]:
    """Each file, split at every track start that falls inside it."""
    segments: list[Segment] = []
    file_start = 0
    for index, frames in enumerate(file_frames):
        cuts = sorted(
            {0, frames}
            | {s - file_start for s in starts if file_start < s < file_start + frames}
        )
        for skip, until in zip(cuts, cuts[1:], strict=False):
            segments.append(Segment(index, skip, until))
        file_start += frames
    return tuple(segments)


def build_geometry(plan: FolderPlan, file_frames: Sequence[int]) -> DiscGeometry | str:
    """The disc's geometry, or a sentence saying why these files cannot make one."""
    if len(file_frames) != len(plan.files):
        return f"{len(file_frames)} file lengths were read for {len(plan.files)} files"
    for name, frames in zip(plan.files, file_frames, strict=True):
        if not isinstance(frames, int) or isinstance(frames, bool) or frames <= 0:
            return f"{name} holds no audio, so it cannot be checked."
        if frames % SAMPLES_PER_SECTOR:
            return (
                f"{name} is {frames:,} samples long, which is not a whole number of "
                "CD sectors (588 samples each). It was not ripped straight from a CD, "
                "or it was edited afterwards, so neither AccurateRip nor CTDB can "
                "hold it."
            )
    offsets = [0]
    for frames in file_frames:
        offsets.append(offsets[-1] + frames)
    total = offsets[-1]
    starts: list[int] = []
    for number, place in enumerate(plan.tracks, start=1):
        start = offsets[place.file_index] + place.index01_sectors * SAMPLES_PER_SECTOR
        if starts and start <= starts[-1]:
            return f"Track {number} starts before track {number - 1} ends, by the cue sheet."
        if start >= total:
            return (
                f"Track {number} starts after the end of the audio, by the cue sheet."
            )
        starts.append(start)
    if not starts or starts[0] != 0:
        return "Track 1 does not start at the start of the audio."
    toc = DiscToc(
        track_offsets=tuple(LEAD_IN_SECTORS + s // SAMPLES_PER_SECTOR for s in starts),
        leadout=LEAD_IN_SECTORS + total // SAMPLES_PER_SECTOR,
    )
    return DiscGeometry(
        toc=toc,
        track_starts=tuple(starts),
        total_frames=total,
        segments=_segments(starts, file_frames),
        file_frames=tuple(file_frames),
    )
