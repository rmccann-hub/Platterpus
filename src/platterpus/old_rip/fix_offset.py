# SPDX-License-Identifier: GPL-3.0-only
"""Write offset-corrected copies of an old rip into a NEW folder, and verify each (R204).

When Check an old rip finds the rip matches only with its audio moved
(``old_rip/judge.OffsetFinding``), this writes the corrected rip, the way
CUETools, XLD and a Linux ripper's ``image verify`` offer to:

1. **Into a new folder only.** The folder is checked first
   (``shift.destination_problem``) and made with ``exist_ok=False``; the
   originals are opened only to be read.
2. **FLAC stays the master** (Critical rule 4): each file is re-encoded as FLAC
   from the shifted PCM through the FLAC rewrite adapter
   (``adapters/flac_rewrite.FlacRewriter``, the CTDB repair's), which then copies
   every metadata block of the original whole: tags, embedded cover art, any
   cuesheet. Picture files and the cue sheet beside the rip are copied too.
3. **Verified before it is called done**, per file: the new file is decoded
   again and must give exactly the PCM intended (same length, same CRC-32); and
   then, over the whole corrected rip, every track's AccurateRip v1 and v2 must
   equal what the check measured at the offset (and AccurateRip's answer for
   them is recorded).
4. **All or nothing.** Any failure or a cancel removes the new folder (only ever
   the one this run made), so a half-written copy never sits beside the rip
   looking finished.

Blocking (decodes and encodes the whole disc): the worker's thread only. Never
raises: the outcome says what happened.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import zlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from platterpus.accuraterip_crc import AccurateRipCrcs
from platterpus.accuraterip_db_answer import ArDbAnswer
from platterpus.adapters.flac_rewrite import FlacRewriter
from platterpus.old_rip.ar_exact import ExactPass
from platterpus.old_rip.ar_sweep import frames_of
from platterpus.old_rip.check import OldRipCheck
from platterpus.old_rip.folder import FolderPlan
from platterpus.old_rip.geometry import DiscGeometry
from platterpus.old_rip.judge import OffsetFinding, best_answer
from platterpus.old_rip.shift import shifted_file_pcm

log = logging.getLogger(__name__)

#: ``(path, skip, until) -> PCM``: the check's span decoder.
SpanDecoder = Callable[[Path, int, int], bytes]


@dataclass(frozen=True)
class FixOutcome:
    """What writing the corrected copies did. ``done`` only when every check passed.

    ``tracks`` holds each track's checksums in the NEW files and AccurateRip's
    answer for them (v1, v2), filled once every file verified.
    """

    destination: Path
    done: bool
    reason: str = ""
    cancelled: bool = False
    files: tuple[str, ...] = ()
    tracks: tuple[tuple[int, AccurateRipCrcs | None, ArDbAnswer, ArDbAnswer], ...] = ()


class _Stop(Exception):
    def __init__(self, reason: str, *, cancelled: bool = False) -> None:
        super().__init__(reason)
        self.reason: str = reason
        self.cancelled: bool = cancelled


def write_corrected(
    check: OldRipCheck,
    destination: Path,
    *,
    decode_span: SpanDecoder,
    rewriter: FlacRewriter,
    cancelled: Callable[[], bool] = lambda: False,
    progress: Callable[[int, int, str], None] = lambda _d, _t, _w: None,
) -> FixOutcome:
    """Write and verify the corrected copies; remove the folder on any failure."""
    plan, geometry, finding = check.plan, check.geometry, check.offset
    if plan is None or geometry is None or finding is None or not check.can_fix_offset:
        return FixOutcome(destination, False, "there is no offset to correct")
    missing = rewriter.missing()
    if missing:
        return FixOutcome(
            destination,
            False,
            f"{missing}; install it with Settings → Run setup again…",
        )
    try:
        destination.mkdir(exist_ok=False)
    except OSError as exc:
        return FixOutcome(destination, False, f"could not make {destination}: {exc}")
    try:
        job = _Job(
            plan, geometry, finding, destination, decode_span, cancelled, progress
        )
        written = job.write_all(rewriter)
        tracks = job.verify_accuraterip(written, check)
        job.copy_beside()
    except _Stop as stop:
        shutil.rmtree(destination, ignore_errors=True)
        log.warning(
            "corrected copies not kept (%s); %s removed", stop.reason, destination
        )
        return FixOutcome(destination, False, stop.reason, cancelled=stop.cancelled)
    log.info("offset-corrected copies written and verified in %s", destination)
    return FixOutcome(destination, True, files=tuple(written), tracks=tracks)


def _decode(
    decode_span: SpanDecoder,
    path: Path,
    skip: int,
    until: int,
    cancelled: Callable[[], bool],
) -> bytes:
    if cancelled():
        raise _Stop("cancelled", cancelled=True)
    try:
        return decode_span(path, skip, until)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        if cancelled():
            raise _Stop("cancelled", cancelled=True) from exc
        raise _Stop(f"could not decode {path.name}: {exc}") from exc


@dataclass(frozen=True)
class _Job:
    """One run's inputs, so each step below takes them typed and checked once."""

    plan: FolderPlan
    geometry: DiscGeometry
    finding: OffsetFinding
    destination: Path
    decode_span: SpanDecoder
    cancelled: Callable[[], bool]
    progress: Callable[[int, int, str], None]

    def decode(self, path: Path, skip: int, until: int) -> bytes:
        return _decode(self.decode_span, path, skip, until, self.cancelled)

    def write_all(self, rewriter: FlacRewriter) -> list[str]:
        """Encode each corrected file, copy its metadata, and decode it back."""
        offset = self.finding.offset
        shift = abs(offset)
        frames = self.geometry.file_frames
        sources = [self.plan.folder / name for name in self.plan.files]
        count = len(sources)
        written: list[str] = []
        for index, source in enumerate(sources):
            self.progress(
                index, 2 * count, f"Writing corrected copy {index + 1} of {count}"
            )
            current = self.decode(source, 0, frames[index])
            before = after = b""
            if offset > 0 and index + 1 < count:
                after = self.decode(sources[index + 1], 0, shift)
            if offset < 0 and index > 0:
                before = self.decode(
                    sources[index - 1], frames[index - 1] - shift, frames[index - 1]
                )
            try:
                pcm = shifted_file_pcm(current, before, after, offset)
            except ValueError as exc:
                raise _Stop(f"{source.name}: {exc}") from exc
            target = self.destination / source.name
            why = rewriter.encode(pcm, target) or rewriter.copy_metadata(source, target)
            if why:
                raise _Stop(f"{source.name}: {why}", cancelled=self.cancelled())
            again = self.decode(target, 0, len(pcm) // 4)
            if len(again) != len(pcm) or zlib.crc32(again) != zlib.crc32(pcm):
                raise _Stop(f"{target.name} did not decode back to the corrected audio")
            written.append(source.name)
        return written

    def _new_files(self, written: list[str]) -> Iterator[bytes]:
        count = len(written)
        for index, name in enumerate(written):
            self.progress(
                count + index,
                2 * count,
                f"Verifying corrected copy {index + 1} of {count}",
            )
            yield self.decode(
                self.destination / name, 0, self.geometry.file_frames[index]
            )

    def verify_accuraterip(
        self, written: list[str], check: OldRipCheck
    ) -> tuple[tuple[int, AccurateRipCrcs | None, ArDbAnswer, ArDbAnswer], ...]:
        """Every track's checksums in the NEW files must be the ones measured at the offset."""
        exact = ExactPass(self.geometry.track_starts, self.geometry.total_frames, [0])
        for words in frames_of(self._new_files(written)):
            exact.feed(words)
        measured = exact.result()
        rows: list[tuple[int, AccurateRipCrcs | None, ArDbAnswer, ArDbAnswer]] = []
        for track in range(1, self.geometry.track_count + 1):
            now = measured.get((track, 0))
            expected = self.finding.crcs.get(track)
            if expected is not None and now != expected:
                raise _Stop(
                    f"track {track} of the corrected copy does not give the checksums "
                    "measured at the offset"
                )
            v1, v2 = best_answer(check.accuraterip, track, now)
            rows.append((track, now, v1, v2))
        return tuple(rows)

    def copy_beside(self) -> None:
        """Copy the picture files and the cue sheet beside the rip into the new folder."""
        extras = list(self.plan.covers) + (
            [self.plan.cue_name] if self.plan.cue_name else []
        )
        for name in extras:
            try:
                shutil.copy2(self.plan.folder / name, self.destination / name)
            except OSError as exc:
                raise _Stop(f"could not copy {name}: {exc}") from exc
