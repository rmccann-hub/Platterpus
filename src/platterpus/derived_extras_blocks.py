# SPDX-License-Identifier: GPL-3.0-only
"""The report's ``derived_extras`` block (schema 49), as TypedDicts.

What the post-rip step after the format copy wrote into the rip report: HDCD
(TASKS R202), the de-emphasised copy (R203) and the disc image (R201). Its own
module, as ``report_types`` takes its other newer blocks from beside the code
that writes them, because ``report_types.py`` is past the size the code
conventions ask for. Each ``to_json`` that fills a block is annotated with it,
so mypy holds the writer to this shape.
"""

from __future__ import annotations

from typing import TypedDict


class DerivedFileBlock(TypedDict):
    """One derived file that failed, or the image's encode (``DerivedFile``)."""

    path: str
    error: str | None
    #: ffmpeg's exit code, argv and output (``ToolRun.to_json``).
    run: dict[str, object] | None


class HdcdTrackBlock(TypedDict):
    """One file's HDCD answer (``hdcd_detect.TrackHdcd``)."""

    file: str
    #: ``detected`` / ``not_detected`` / ``not_determined``.
    state: str
    peak_extend: str | None
    max_gain_adjustment_db: float | None
    transient_filter: str | None
    detectable_errors: int | None
    #: The filter's summary line as printed.
    line: str | None
    reason: str | None
    run: dict[str, object] | None


class HdcdBlock(TypedDict):
    """``derived_extras.hdcd`` (``hdcd_detect.HdcdReport``)."""

    state: str
    #: Always false: the master is never HDCD-decoded.
    decoded: bool
    detected_tracks: list[str]
    error: str | None
    tracks: list[HdcdTrackBlock]


class DeemphasisBlock(TypedDict):
    """``derived_extras.deemphasis`` (``derived_extras.DeemphasisResult``)."""

    outcome: str
    folder: str
    flagged: list[str]
    copied_unchanged: list[str]
    preemphasis_not_stated: list[str]
    #: The ffmpeg filter chain the flagged tracks went through.
    filter: str
    reason: str | None
    #: Only the copies that failed, with ffmpeg's words.
    files: list[DerivedFileBlock]


class DiscImageBlock(TypedDict):
    """``derived_extras.disc_image`` (``disc_image.DiscImageResult``)."""

    style: str
    #: ``built`` / ``refused`` / ``failed`` / ``mismatch``.
    outcome: str
    reason: str | None
    image: str | None
    cue: str | None
    folder: str
    tracks: int
    total_frames: int
    log_disagrees: list[int]
    pcm_matches_tracks: bool | None
    #: True only when the PCM matched: the tracks' AccurateRip and CTDB results
    #: are then the image's.
    verdicts_carry_over: bool
    encode: DerivedFileBlock | None
    notes: list[str]


class DerivedExtrasBlock(TypedDict):
    """``derived_extras`` (v49): each part null when it was not asked for."""

    failed: str | None
    hdcd: HdcdBlock | None
    deemphasis: DeemphasisBlock | None
    disc_image: DiscImageBlock | None
