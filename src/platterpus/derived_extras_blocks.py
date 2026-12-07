# SPDX-License-Identifier: GPL-3.0-only
"""The report's ``derived_extras`` block (schema 49, ``formats`` 50), as TypedDicts.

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


class ExtraFormatBlock(TypedDict):
    """One of ``derived_extras.formats`` (v50; ``extra_formats.ExtraFormatResult``)."""

    format: str
    extension: str
    transcoded: int
    #: Why the format could not be made at all (ffmpeg missing), else null.
    error: str | None
    #: Each master whose copy failed, with ffmpeg's own words.
    failures: list[dict[str, object]]
    #: The argv the first copy was encoded with, as spawned.
    encoder_argv: list[str]
    #: Which check applied: identical PCM (lossless) or a clean decode (lossy).
    lossless: bool
    verify_checked: int
    verify_expected: int
    verify_failures: list[str]
    verify_mismatches: list[str]
    verify_error: str | None
    ok: bool
    #: MP3, Opus and Vorbis: the loudness measured on the copies themselves
    #: (``mp3_replaygain.Mp3ReplayGain.to_json``); null for the lossless formats.
    replaygain: dict[str, object] | None


class PlaylistBlock(TypedDict):
    """One of ``derived_extras.playlists`` (v50; ``playlist.PlaylistFile``)."""

    #: ``flac`` for the masters' playlist, else the derived format it lists.
    format: str
    path: str
    entries: int
    #: Tracks with no file in this format, so not listed.
    missing: list[str]
    error: str | None


class DerivedExtrasBlock(TypedDict):
    """``derived_extras`` (v49): each part null when it was not asked for."""

    failed: str | None
    hdcd: HdcdBlock | None
    deemphasis: DeemphasisBlock | None
    disc_image: DiscImageBlock | None
    #: v50 (TASKS R216): the formats made beside the Output format's, in order.
    formats: list[ExtraFormatBlock] | None
    #: v50 (TASKS R218): the M3U playlists written beside the tracks.
    playlists: list[PlaylistBlock] | None


def extra_format_findings(block: object) -> list[tuple[str, str, str]]:
    """The report's ``issues`` rows for the extra formats, read off their block.

    The same three codes, and the same severities, the Output format's copy
    raises (``rip_report._issues``), each naming its format, so a second format
    that failed is as visible as the first. Pure; reads the serialised block,
    so it says what the report shows. Never raises on an odd block.
    """
    formats = block.get("formats") if isinstance(block, dict) else None
    found: list[tuple[str, str, str]] = []
    for row in formats if isinstance(formats, list) else []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("format") or "?")
        if row.get("verify_mismatches"):
            found.append((
                "error", "derived_mismatch",
                f"a lossless {name} copy is NOT bit-identical to the FLAC master",
            ))  # fmt: skip
        elif row.get("verify_failures"):
            found.append((
                "warning", "derived_verify_failed",
                f"a {name} copy could not be decoded/verified",
            ))  # fmt: skip
        if row.get("error") or row.get("failures"):
            found.append((
                "warning", "transcode_failed",
                f"one or more {name} copies could not be produced "
                "(the FLAC master was kept)",
            ))  # fmt: skip
    return found
