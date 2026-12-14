# SPDX-License-Identifier: GPL-3.0-only
"""Run Check an old rip: decode, hash, look up, judge (TASKS R204).

The one place the steps are put in order, with every tool injected
(:class:`CheckTools`), so the whole check runs in a test on generated PCM and
fake databases, and the worker (``workers/old_rip_worker.py``) hands in killable
``flac``/``metaflac`` runs and the real database clients. Blocking: it decodes
the whole disc two or three times, so it runs only on that worker's thread.

**The steps** (:func:`run_check`):

1. **Shape and length** of every file (``metaflac``): CD audio only (44.1 kHz,
   16-bit, stereo), and whole CD sectors (``geometry.build_geometry``). Each
   refusal is a sentence the window shows.
2. **Pass 1, one decode of the disc** feeds two measurements at once: every
   track's AccurateRip v1 and v2 as the rip stands (``ar_exact``) and every
   track's v1, and what narrows its v2, at every offset in ±2939 samples
   (``ar_sweep``).
3. **AccurateRip lookup** by the disc's ID, computed from the TOC (``disc_id``),
   through the AccurateRip adapter (``CLAUDE.md`` Critical rule 1).
4. **CTDB**: the existing verify (``ctdb/verify.verify_rip``), handed the TOC and
   the decode, so it sweeps ±5879 samples, matches per track and locates
   differences exactly as it does after a rip.
5. **Only when nothing matches as the rip stands**: the offsets the sweep and
   CTDB point to are computed exactly (pass 2), and the best becomes the
   :class:`~platterpus.old_rip.judge.OffsetFinding`.
6. **Judge** each track (``judge.judge_track``).

Never raises: a refusal or a failure is :attr:`OldRipCheck.problem`, a cancel is
:attr:`OldRipCheck.cancelled`.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

from platterpus.adapters.accuraterip_db import AccurateRipDbClient, DbarLookup
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.ctdb.decode import DecoderUnavailable
from platterpus.ctdb.repair_run import differs_from_strongest
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict, verify_rip
from platterpus.old_rip.ar_exact import ExactPass
from platterpus.old_rip.ar_sweep import OffsetSweep, frames_of
from platterpus.old_rip.disc_id import accuraterip_disc_id
from platterpus.old_rip.folder import FolderPlan
from platterpus.old_rip.geometry import DiscGeometry, build_geometry
from platterpus.old_rip.judge import (
    NOT_DETERMINED,
    OffsetFinding,
    TrackJudgement,
    disc_verdict,
    find_offset,
    judge_track,
    offset_candidates,
)

log = logging.getLogger(__name__)

#: The only audio both databases hold: (sample rate, bits, channels).
CD_SHAPE: tuple[int, int, int] = (44100, 16, 2)


@dataclass(frozen=True)
class CheckTools:
    """Everything the check reaches outside itself. Each callable may block."""

    total_samples: Callable[[Path], int]
    stream_shape: Callable[[Path], tuple[int, int, int] | str]
    decode_span: Callable[[Path, int, int], bytes]
    accuraterip: AccurateRipDbClient
    ctdb: CTDBClient
    #: ``(done, total, what)``: decodes finished, decodes planned, the step's words.
    progress: Callable[[int, int, str], None] = lambda _d, _t, _w: None
    cancelled: Callable[[], bool] = lambda: False


@dataclass(frozen=True)
class OldRipCheck:
    """What the check found. ``problem`` set means it stopped before judging."""

    folder: Path
    plan: FolderPlan | None = None
    geometry: DiscGeometry | None = None
    problem: str = ""
    cancelled: bool = False
    disc_id: str = ""
    accuraterip: DbarLookup | None = None
    ctdb: CtdbVerifyResult | None = None
    tracks: tuple[TrackJudgement, ...] = ()
    offset: OffsetFinding | None = None
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def verdict(self) -> str:
        """The disc's verdict (``judge.VERDICTS``); not determined when it stopped."""
        if self.problem or self.cancelled:
            return NOT_DETERMINED
        return disc_verdict(self.tracks)

    @property
    def can_fix_offset(self) -> bool:
        """Whether corrected copies can be offered: an offset some track proves."""
        return (
            not self.problem
            and not self.cancelled
            and self.offset is not None
            and bool(self.offset.tracks or self.offset.ctdb_agrees)
        )

    @property
    def can_repair(self) -> bool:
        """Whether the CTDB repair can be offered (it may still refuse, and says why).

        Only when CTDB compared our audio and its strongest entry differs, the
        offset is right (a wrong offset is fixed by shifting, not by repair), and
        each file is one track starting at its file's start: the repair numbers
        the i-th file as the i-th track.
        """
        plan = self.plan
        return (
            not self.problem
            and not self.cancelled
            and self.offset is None
            and plan is not None
            and all(
                p.file_index == i and p.index01_sectors == 0
                for i, p in enumerate(plan.tracks)
            )
            and len(plan.files) == len(plan.tracks)
            and self.ctdb is not None
            and self.ctdb.localisation is not None
            and differs_from_strongest(self.ctdb)
        )


class _Cancelled(Exception):
    """Raised inside the decode loop when the job was cancelled; caught below."""


def shape_problem(name: str, shape: tuple[int, int, int] | str) -> str:
    """Why a file's stream shape cannot be checked, or ``""``. Pure."""
    if isinstance(shape, str):
        return f"{name}: {shape}"
    if tuple(shape) != CD_SHAPE:
        rate, bits, channels = shape
        return (
            f"{name} is {rate} Hz, {bits}-bit, {channels} channel(s); only CD audio "
            "(44,100 Hz, 16-bit, stereo) is in AccurateRip and CTDB."
        )
    return ""


class _Decoder:
    """The disc's PCM in order, one segment at a time, counting for the progress line."""

    def __init__(
        self, plan: FolderPlan, geometry: DiscGeometry, tools: CheckTools
    ) -> None:
        self._paths: list[Path] = [plan.folder / name for name in plan.files]
        self._geometry: DiscGeometry = geometry
        self._tools: CheckTools = tools
        self.done: int = 0
        self.planned: int = 2 * len(geometry.segments)

    def chunks(self, what: str) -> Iterator[bytes]:
        for segment in self._geometry.segments:
            if self._tools.cancelled():
                raise _Cancelled
            self._tools.progress(self.done, self.planned, what)
            try:
                pcm = self._tools.decode_span(
                    self._paths[segment.file_index], segment.skip, segment.until
                )
            except (OSError, RuntimeError, subprocess.TimeoutExpired):
                if self._tools.cancelled():
                    raise _Cancelled from None
                raise
            self.done += 1
            yield pcm
        self._tools.progress(self.done, self.planned, what)


def _prepare(plan: FolderPlan, tools: CheckTools) -> DiscGeometry | str:
    """Read every file's shape and length, and build the geometry; or say why not."""
    lengths: list[int] = []
    for name in plan.files:
        path = plan.folder / name
        problem = shape_problem(name, tools.stream_shape(path))
        if problem:
            return problem
        lengths.append(tools.total_samples(path))
    return build_geometry(plan, lengths)


def run_check(plan: FolderPlan, tools: CheckTools) -> OldRipCheck:
    """Check the rip ``plan`` describes. Never raises."""
    base = OldRipCheck(plan.folder, plan, notes=plan.notes)
    try:
        return _run(plan, tools, base)
    except _Cancelled:
        return OldRipCheck(plan.folder, plan, cancelled=True, notes=plan.notes)
    except DecoderUnavailable as exc:
        return OldRipCheck(
            plan.folder,
            plan,
            problem=f"{exc}. Install flac and metaflac (Settings → Run setup again…).",
            notes=plan.notes,
        )
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        log.warning("Check an old rip stopped: %s", exc)
        return OldRipCheck(
            plan.folder, plan, problem=f"The check stopped: {exc}", notes=plan.notes
        )


def _run(plan: FolderPlan, tools: CheckTools, base: OldRipCheck) -> OldRipCheck:
    built = _prepare(plan, tools)
    if isinstance(built, str):
        return OldRipCheck(plan.folder, plan, problem=built, notes=plan.notes)
    geometry = built
    decoder = _Decoder(plan, geometry, tools)
    starts, total, count = (
        geometry.track_starts,
        geometry.total_frames,
        geometry.track_count,
    )

    # Pass 1: one decode feeds the exact checksums at 0 and the v1 sweep.
    exact = ExactPass(starts, total, [0])
    sweep = OffsetSweep(starts, total)
    for words in frames_of(decoder.chunks("Reading the audio for AccurateRip")):
        exact.feed(words)
        sweep.feed(words)
    at_zero = exact.result()

    disc = accuraterip_disc_id(geometry.toc)
    tools.progress(decoder.done, decoder.planned, "Asking AccurateRip")
    lookup = tools.accuraterip.lookup(disc, count)

    if tools.cancelled():
        raise _Cancelled
    ctdb = verify_rip(
        [plan.folder / name for name in plan.files],
        tools.ctdb,
        toc=geometry.toc,
        pcm_chunks=lambda: decoder.chunks("Checking CTDB"),
    )
    ctdb_tracks = {t.track: t for t in ctdb.tracks}
    ctdb_in_db = ctdb.verdict in (Verdict.MATCH, Verdict.NO_MATCH) or bool(ctdb.entries)

    plain = [
        judge_track(
            t,
            at_zero.get((t, 0)),
            lookup,
            ctdb_tracks.get(t),
            ctdb_in_database=ctdb_in_db,
        )
        for t in range(1, count + 1)
    ]
    finding: OffsetFinding | None = None
    nothing_matches = not any(j.verdict == "verified" for j in plain)
    ctdb_offset = ctdb.matched_offset if ctdb.verdict is Verdict.MATCH else None
    if nothing_matches and ctdb_offset != 0:
        candidates = offset_candidates(sweep.result(), lookup, ctdb_offset)
        if candidates:
            decoder.planned += len(geometry.segments)
            shifted = ExactPass(starts, total, candidates)
            for words in frames_of(decoder.chunks("Measuring the shifted audio")):
                shifted.feed(words)
            finding = find_offset(
                shifted.result(), candidates, lookup, count, ctdb_offset
            )
    tracks = tuple(
        judge_track(
            t,
            at_zero.get((t, 0)),
            lookup,
            ctdb_tracks.get(t),
            ctdb_in_database=ctdb_in_db,
            shifted=finding,
        )
        for t in range(1, count + 1)
    )
    tools.progress(decoder.planned, decoder.planned, "Done")
    return OldRipCheck(
        plan.folder,
        plan,
        geometry,
        disc_id=disc.text,
        accuraterip=lookup,
        ctdb=ctdb,
        tracks=tracks,
        offset=finding,
        notes=base.notes,
    )
