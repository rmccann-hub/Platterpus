# SPDX-License-Identifier: GPL-3.0-only
"""Post-rip transcode of the rip's FLAC output to the derived formats.

The ripper always rips to FLAC (cyanrip is invoked with ``-o flac``). When the
user picks a different output format, the GUI keeps that FLAC as the archival
master and **derives** the chosen format from it with a post-rip ffmpeg
re-encode — this adapter. One uniform path, independent of the backend, means
the MP3 is always best-practice VBR (cyanrip's *native* MP3 is only CBR), and
there is always a lossless FLAC master (the north star).
Design of record: ``docs/archive/mp3-wav-support-2026-06.md`` (archived once
multi-format shipped, so the path moved — the content did not).

**The FLAC stays the archival master.** We write a NEW sibling file next to each
FLAC (``01 - x.flac`` → ``01 - x.mp3``/``.wv``/``.wav``) and never touch the
FLAC. The derived file is additive.

Per format (facts verified against upstream docs;
docs/archive/mp3-wav-support-2026-06.md §3):
  * **MP3** (lossy) — libmp3lame VBR ``-q:a N`` (== lame ``-V N``; N=0 ≈ the
    highest VBR, ~245 kbps), joint-stereo left on (ffmpeg default). The LAME
    ``-q4`` noise-shaping bug is CBR/ABR-only, so VBR is unaffected. Tags **and**
    embedded cover art carry over (``-map_metadata 0`` + copying the
    attached-picture stream → ID3 APIC), except the FLAC's ReplayGain figures,
    which are measured again on the finished MP3 (``mp3_replaygain``), and the
    master's ``LYRICS``, which ffmpeg writes as a ``TXXX`` frame named "USLT"
    and ``id3_lyrics`` turns into the ``USLT`` frame players read (TASKS R352).
  * **WavPack** (``.wv``, lossless) — ``-c:a wavpack`` (lossless by default;
    verified bit-identical PCM round-trip). Text tags carry over to APEv2
    (``-map_metadata 0``), but ffmpeg's WavPack muxer can hold **only the audio
    stream** ("This muxer only supports a single WavPack stream"), so the
    embedded cover is dropped here — the front cover still lands in the album
    folder as ``cover.<ext>`` via the cover-art step (the universal image
    guarantee). Embedding art *inside* the ``.wv`` needs the standalone
    ``wavpack`` tool (APEv2 binary tag) — a documented future enhancement.
  * **WAV** — 16-bit LE PCM (CD format). ffmpeg copies the master's tags by
    default, but RIFF's INFO chunk holds only title, artist, album, track number,
    year and genre: album artist, disc number, the MusicBrainz IDs and the cover
    art are lost. The GUI warns about that separately (WavPack is the
    lossless-with-tags answer instead).

Four more, approved by the owner on 2026-11-25 (TASKS R217, PLANNING KDD-48),
each with ffmpeg's own encoder and measured on ffmpeg 6.1.1 (2026-12-05):
  * **ALAC** (``.m4a``, lossless) — ``-c:a alac`` in the ``ipod`` muxer. The
    cover rides along as the iTunes ``covr`` picture. ffmpeg's MP4 muxer writes
    only the iTunes tags it knows (title, artist, album, album artist, year,
    genre, track and disc number), so ISRC, the MusicBrainz IDs and the
    ReplayGain figures are lost: :data:`FORMAT_LOSSES` says so to the user.
  * **AIFF** (``.aiff``, lossless) — 16-bit big-endian PCM with an ID3v2 tag
    (``-write_id3v2 1``): every tag and the cover carry over.
  * **Opus** (``.opus``, lossy) — libopus at the *Opus bitrate* setting (VBR,
    160 kbit/s by default), which decodes at 48 kHz, as every Opus file does.
  * **Vorbis** (``.ogg``, lossy) — libvorbis at the *Vorbis quality* setting
    (6 by default).
    Both Ogg formats carry every tag as a Vorbis comment, but ffmpeg's Ogg
    muxer cannot hold a picture stream ("Unsupported codec id in stream 1"), so
    the cover goes in the album folder, as for WavPack. Both drop the master's
    loudness tags, as MP3 does (a figure measured before a lossy encode
    describes another signal), and since the owner's "Do all" of 2026-12-05
    both are measured again on the finished copy, as MP3 is
    (``mp3_replaygain``): Vorbis gets the ``REPLAYGAIN_*`` set, Opus the
    ``R128_*`` gains its specification asks for (RFC 7845 §5.2.1).

One more, TASKS R318 (the parity audit of 2026-12-09; the owner's "One release,
everything" of 2026-12-16), measured on ffmpeg 6.1.1 the same day:
  * **AAC** (``.m4a``, lossy) — ffmpeg's own ``aac`` encoder (never libfdk, which
    distributions do not ship) at the *AAC bitrate* setting, 256 kbit/s by
    default, in the same ``ipod`` muxer as ALAC, so it keeps exactly what ALAC
    keeps: the common iTunes tags (composer among them) and the cover, but not
    ISRC, the MusicBrainz IDs, ReplayGain or the classical work tags. A
    **bitrate**, not ``-q:a``: the encoder's quality scale changed meaning when
    newer FFmpeg made a new coder the default (the current manual describes
    ``q`` for the ``nmr`` coder, which 6.1.1 does not have), while a bitrate
    means the same on every build. Not measured again for ReplayGain: the
    ``ipod`` muxer has no tag that holds it, which ``FORMAT_LOSSES`` says.
    ALAC and AAC share ``.m4a``, so one rip makes at most one of them
    (:func:`extension_clash`): the second would overwrite the first's files.

**Each encoder setting is checked here, at the argv** (:func:`quality_problem`):
a value outside its range is refused before ffmpeg runs, whatever the caller
validated, because this is the one place every encode passes.

Each file is encoded to a sibling temp and then **atomically renamed in**, so a
failure (or a crash) never leaves a half-written output. Best-effort; **never
raises**.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus.adapters import id3_lyrics, mp3_replaygain
from platterpus.adapters.at_once import run_at_once
from platterpus.adapters.tool_run import ToolRun, ToolRunner, make_runner
from platterpus.derived_extras_blocks import DerivedFileBlock
from platterpus.sibling_names import transcode_temp_name
from platterpus.tool_paths import resolve_tool

log = logging.getLogger(__name__)

_FFMPEG_BINARY: str = resolve_tool("ffmpeg")
# Formats this adapter knows how to produce, mapped to their file extension.
# Anything else (e.g. "flac") is a no-op — the rip already produced the FLAC,
# there's nothing to transcode. Note WavPack's extension is ".wv", not
# "wavpack", so we can't derive the suffix from the format name alone.
_FORMAT_EXT: dict[str, str] = {
    "mp3": "mp3",
    "wavpack": "wv",
    "wav": "wav",
    # TASKS R217 (KDD-48). ALAC lives in an MP4 container, whose usual audio
    # extension is ".m4a"; Vorbis lives in Ogg, whose usual one is ".ogg".
    "alac": "m4a",
    "aiff": "aiff",
    "opus": "opus",
    "vorbis": "ogg",
    # TASKS R318: AAC in the same MP4 container as ALAC, so the same ".m4a";
    # `extension_clash` stops one rip making both.
    "aac": "m4a",
}
# Public so the GUI can tell whether a chosen output_format needs a transcode
# (anything here) or is the native rip format ("flac" → no-op).
SUPPORTED_FORMATS: frozenset[str] = frozenset(_FORMAT_EXT)


def extension_for(fmt: str) -> str | None:
    """The file extension a transcode target lands as (``"mp3"`` → ``"mp3"``,
    ``"wavpack"`` → ``"wv"``), or None for a format this adapter doesn't produce.

    The single source of truth for the derived-file suffix, so the derived-file
    verifier finds exactly what the transcoder wrote (WavPack's ``.wv`` ≠ its
    format name, so the suffix can't be derived from the name alone)."""
    return _FORMAT_EXT.get(fmt)


# Of the transcode targets, only MP3 carries the embedded cover through (ffmpeg
# copies the FLAC's attached picture → ID3 APIC). WavPack's muxer can't hold a
# second stream and WAV/RIFF can't hold art at all — so for those, the GUI must
# keep the front cover in the album folder as cover.<ext> instead (the only way
# those formats get a visible cover). The GUI consults this to force a folder
# save. (FLAC, the always-kept master, embeds its own cover and isn't here.)
EMBEDS_COVER_ART: frozenset[str] = frozenset({"mp3", "alac", "aiff", "aac"})
#: The derived formats that hold exactly the master's audio, so the verifier
#: proves each one bit-identical to its FLAC (``adapters/derived_verify.py``).
#: The rest are lossy, and are proved to decode whole instead.
LOSSLESS_FORMATS: frozenset[str] = frozenset({"wavpack", "wav", "alac", "aiff"})
#: What each derived format cannot carry from the master, in the user's words
#: (measured on ffmpeg 6.1.1, 2026-12-05). The Settings window shows the line
#: for each format chosen, the way it always warned about WAV; a format that
#: keeps everything has no line. The folder copy of the cover
#: (``cover.<ext>``) is saved whenever a chosen format cannot embed it, which is
#: why WavPack has no line: its tags all carry, and its Settings label already
#: says the cover is kept (beside the files).
FORMAT_LOSSES: dict[str, str] = {
    "wav": (
        "WAV keeps only basic tags (title, artist, album, track number, year and "
        "genre) and no cover art"
    ),
    "alac": (
        "ALAC keeps the common tags and the cover, but not ISRC, the MusicBrainz "
        "IDs or ReplayGain"
    ),
    "opus": "Opus keeps every tag; its cover goes in the album folder only",
    "vorbis": "Vorbis keeps every tag; its cover goes in the album folder only",
    # TASKS R318, measured on ffmpeg 6.1.1 (2026-12-16): the same `ipod` muxer as
    # ALAC, so the same tags kept and lost.
    "aac": (
        "AAC keeps the common tags and the cover, but not ISRC, the MusicBrainz "
        "IDs or ReplayGain"
    ),
}
#: libopus's target bitrate in kbit/s (VBR), Settings' *Opus bitrate*. 160 is the
#: default: a generous listening copy, about a ninth of the CD's 1411 kbit/s.
#: The range keeps to what makes sense for stereo music: libopus accepts 6 to
#: 510, but below 64 stereo music audibly suffers and above 256 Opus gains
#: nothing a lossless format would not give better. Settings' spin box and the
#: validator read these bounds (``settings_validation``), so they cannot drift.
OPUS_BITRATE_KBPS_DEFAULT: Final[int] = 160
OPUS_BITRATE_KBPS_MIN: Final[int] = 64
OPUS_BITRATE_KBPS_MAX: Final[int] = 256
#: libvorbis's quality (``-q:a``), Settings' *Vorbis quality*: 6 by default
#: (libvorbis aims it near 192 kbit/s). libvorbis's own scale runs -1 to 10;
#: -1 is a speech-grade setting, so the range here starts at 0.
VORBIS_QUALITY_DEFAULT: Final[int] = 6
VORBIS_QUALITY_MIN: Final[int] = 0
VORBIS_QUALITY_MAX: Final[int] = 10
#: ffmpeg's own AAC encoder's bitrate in kbit/s, Settings' *AAC bitrate* (TASKS
#: R318). 256 is the default, the rate the iTunes Store sells AAC at. The range
#: keeps to what that encoder does well for stereo music: below 96 it audibly
#: suffers (the reason FFmpeg's guides point low rates at other encoders), and
#: 320 is the most a listening copy needs; past that a lossless format is the
#: better choice. Settings and the validator read these bounds.
AAC_BITRATE_KBPS_DEFAULT: Final[int] = 256
AAC_BITRATE_KBPS_MIN: Final[int] = 96
AAC_BITRATE_KBPS_MAX: Final[int] = 320
#: MP3's VBR quality range (``-q:a``, == lame ``-V``): 0 best, 9 smallest.
MP3_QUALITY_MIN: Final[int] = 0
MP3_QUALITY_MAX: Final[int] = 9
#: The derived formats whose copies get ReplayGain measured on themselves: the
#: lossy ones, whose master's figures were dropped at the encode.
REMEASURED_FORMATS: Final[frozenset[str]] = frozenset({"mp3", "opus", "vorbis"})


def quality_problem(
    fmt: str,
    mp3_vbr_quality: int,
    opus_bitrate_kbps: int,
    vorbis_quality: int,
    aac_bitrate_kbps: int = AAC_BITRATE_KBPS_DEFAULT,
) -> str:
    """Why ``fmt``'s encoder setting cannot reach ffmpeg, or ``""``. Pure.

    The argv chokepoint (CLAUDE.md: a dependency's input satisfies its contract,
    range as well as syntax, enforced by code where the argv is built). Only the
    setting the format uses is asked about; a bool is not a number here.
    """
    checks = {
        "mp3": ("MP3 VBR quality", mp3_vbr_quality, MP3_QUALITY_MIN, MP3_QUALITY_MAX),
        "opus": (
            "Opus bitrate (kbit/s)", opus_bitrate_kbps,
            OPUS_BITRATE_KBPS_MIN, OPUS_BITRATE_KBPS_MAX,
        ),
        "vorbis": (
            "Vorbis quality", vorbis_quality, VORBIS_QUALITY_MIN, VORBIS_QUALITY_MAX,
        ),
        "aac": (
            "AAC bitrate (kbit/s)", aac_bitrate_kbps,
            AAC_BITRATE_KBPS_MIN, AAC_BITRATE_KBPS_MAX,
        ),
    }  # fmt: skip
    if fmt not in checks:
        return ""
    label, value, low, high = checks[fmt]
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not low <= value <= high
    ):
        return f"{label} {value!r} is outside {low} to {high}; nothing was encoded"
    return ""


def extension_clash(fmt: str, made: Sequence[str]) -> str:
    """The format in ``made`` whose files ``fmt``'s would overwrite, or ``""``. Pure.

    Every derived file is its FLAC's name with the format's extension, so two
    formats with one extension (ALAC and AAC, both ``.m4a``, TASKS R318) would
    write the same files and the second would silently replace the first's. The
    same format named twice is no clash (it is made once). Settings refuses such
    a pair (``settings_validation``); this is the check where the files are
    written, whatever the caller checked.
    """
    ext = _FORMAT_EXT.get(fmt)
    if ext is None:
        return ""
    return next(
        (other for other in made if other != fmt and _FORMAT_EXT.get(other) == ext),
        "",
    )


# Transcoding one CD track is quick (seconds), but give a generous per-file
# bound for slow hardware / long tracks.
_TIMEOUT_S: float = 300.0

# A runner takes the ffmpeg argv and returns everything ffmpeg said (injectable so
# tests run without a real ffmpeg). It used to return a bare exit code, which is why
# a failed transcode could name the file and never the reason — see
# `platterpus.adapters.tool_run`.
Runner = ToolRunner

_default_runner: ToolRunner = make_runner(
    timeout_s=_TIMEOUT_S,
    tool="ffmpeg",
    code="transcode.failed",
    where="adapters.transcode.transcode_files",
)
#: The runner a caller wraps to count each file as it finishes (TASKS R263,
#: the post-rip time left: `work_progress.WorkCounter.counting`).
DEFAULT_RUNNER: Final[ToolRunner] = _default_runner


@dataclass(frozen=True)
class TranscodeFailure:
    """One source file that could not be transcoded, **and why**."""

    path: Path
    #: ffmpeg's exit code, argv and complete output for this file. ``None`` when the
    #: encode itself succeeded and the *move into place* is what failed.
    run: ToolRun | None = None
    #: Set when the failure was ours rather than ffmpeg's (an ``os.replace`` that
    #: could not complete, or a success with no output file).
    stage_error: str = ""

    @property
    def reason(self) -> str:
        if self.stage_error:
            return self.stage_error
        return self.run.summary if self.run else "no reason recorded"

    def to_json(self) -> dict[str, object]:
        block: dict[str, object] = {"path": str(self.path), "reason": self.reason}
        if self.run is not None:
            block.update(self.run.to_json())
        return block


@dataclass(frozen=True)
class TranscodeResult:
    """Outcome of transcoding a set of FLAC files to one target format.

    ``transcoded`` is how many sibling files were written; ``failures`` lists
    source paths that could not be transcoded (their FLAC is untouched and no
    output was left behind); ``error`` is set (rest empty) when the step could
    not run at all (e.g. ``ffmpeg`` missing, or an unsupported format). ``ok``
    is True only when it ran and every file was transcoded.

    ``failure_details`` is ``failures`` with ffmpeg's own words attached — one entry
    per failed path, same order.
    """

    transcoded: int = 0
    failures: tuple[Path, ...] = ()
    error: str = ""
    failure_details: tuple[TranscodeFailure, ...] = field(default=())
    #: MP3 only: the ReplayGain tags measured on the MP3s (the FLAC's figures are
    #: dropped at the encode; :mod:`platterpus.adapters.mp3_replaygain`). ``None``
    #: for the other formats and when nothing was written.
    replaygain: mp3_replaygain.Mp3ReplayGain | None = None
    #: The argv the first file that encoded was encoded with, as spawned (the
    #: runner's own copy; ours when a fake reports none). The others differ only
    #: in their paths. Proves which encoder and quality reached ffmpeg (review C4
    #: of the 2026-11-03 Full acceptance run: `mp3_vbr_quality 2` was only ever read back
    #: from Settings). Empty when nothing encoded.
    encoder_argv: tuple[str, ...] = ()

    @property
    def ran(self) -> bool:
        return not self.error

    @property
    def ok(self) -> bool:
        return self.ran and not self.failures

    def reasons(self) -> tuple[str, ...]:
        return tuple(f"{d.path.name}: {d.reason}" for d in self.failure_details)


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def _build_argv(
    binary: str,
    src: Path,
    tmp: Path,
    fmt: str,
    mp3_vbr_quality: int,
    opus_bitrate_kbps: int = OPUS_BITRATE_KBPS_DEFAULT,
    vorbis_quality: int = VORBIS_QUALITY_DEFAULT,
    aac_bitrate_kbps: int = AAC_BITRATE_KBPS_DEFAULT,
) -> list[str]:
    """Build the ffmpeg argv for ``src`` → ``tmp`` in ``fmt``.

    ``tmp`` has a non-format extension (``.transcode.tmp``), so we always pass
    ``-f`` to force the container — ffmpeg can't infer it from the name.
    """
    base = [binary, "-nostdin", "-y", "-i", str(src)]
    if fmt == "mp3":
        return base + [
            "-map_metadata",
            "0",  # carry the Vorbis tags into ID3 ...
            # ... except the FLAC's loudness figures, measured before the lossy
            # encode: they are re-measured on the MP3 after it is written.
            *mp3_replaygain.drop_args(),
            "-id3v2_version",
            "3",  # widest player compatibility
            "-c:v",
            "copy",  # copy the embedded cover (attached pic) → APIC
            "-c:a",
            "libmp3lame",
            "-q:a",
            str(mp3_vbr_quality),  # VBR; == lame -V N
            "-f",
            "mp3",
            str(tmp),
        ]
    if fmt == "wavpack":
        # WavPack: lossless by default. `-map 0:a` = audio only — ffmpeg's
        # WavPack muxer rejects more than one stream, so the embedded cover
        # can't ride along (the folder cover.<ext> covers the image). Text
        # tags carry over to APEv2 via -map_metadata.
        #
        # NOTE: the *muxer* is `wv` (not `wavpack` — that's the *encoder*). We
        # write to a `.transcode.tmp` temp, so ffmpeg can't infer the container
        # from the name and `-f` is required; it must be `wv`. (Passing
        # `-f wavpack` makes ffmpeg abort with "Requested output format
        # 'wavpack' is not known" and write nothing.)
        return base + [
            "-map_metadata",
            "0",
            "-map",
            "0:a",
            "-c:a",
            "wavpack",
            "-f",
            "wv",
            str(tmp),
        ]
    if fmt in ("alac", "aiff", "aac"):
        # All three containers hold the cover: `-map 0:v?` takes it when the FLAC
        # has one (the `?` makes a FLAC without art fine too), copied as it is
        # and marked as the attached picture. AIFF's tags go in an ID3v2 chunk,
        # which ffmpeg writes only when asked (`-write_id3v2 1`). AAC (TASKS
        # R318) is ffmpeg's own `aac` encoder at a bitrate, in ALAC's MP4 flavour.
        encoders = {
            "alac": ["-c:a", "alac", "-f", "ipod"],  # the MP4 flavour iTunes expects
            "aiff": [
                "-c:a", "pcm_s16be",  # AIFF is big-endian PCM
                "-write_id3v2", "1", "-id3v2_version", "3", "-f", "aiff",
            ],
            "aac": ["-c:a", "aac", "-b:a", f"{aac_bitrate_kbps}k", "-f", "ipod"],
        }  # fmt: skip
        encoder = encoders[fmt]
        return base + [
            "-map", "0:a", "-map", "0:v?", "-map_metadata", "0",
            "-c:v", "copy", "-disposition:v", "attached_pic", *encoder, str(tmp),
        ]  # fmt: skip
    if fmt in ("opus", "vorbis"):
        # Lossy, in Ogg: every tag becomes a Vorbis comment, the cover cannot
        # ride along (`-map 0:a`), and the master's loudness figures are
        # dropped, as for MP3, because they describe the audio before the encode.
        quality = (
            ["-c:a", "libopus", "-b:a", f"{opus_bitrate_kbps}k", "-f", "opus"]
            if fmt == "opus"
            else ["-c:a", "libvorbis", "-q:a", str(vorbis_quality), "-f", "ogg"]
        )
        return base + [
            "-map", "0:a", "-map_metadata", "0", *mp3_replaygain.drop_args(),
            *quality, str(tmp),
        ]  # fmt: skip
    # WAV: 16-bit LE PCM (CD format). `-map 0:a` = audio only — explicitly
    # excludes any embedded cover (RIFF can't carry it), so a FLAC with art
    # transcodes cleanly. No `-map_metadata`, but ffmpeg copies the global tags
    # by default, and the RIFF INFO chunk keeps the ones it has a field for:
    # title, artist, album, track number, year, genre (measured, ffmpeg 6.1.1).
    return base + ["-map", "0:a", "-c:a", "pcm_s16le", "-f", "wav", str(tmp)]


@dataclass(frozen=True)
class _Made:
    """What became of one file: exactly one of the copy, a failure, or no ffmpeg."""

    argv: tuple[str, ...] = ()
    dest: Path | None = None
    failure: TranscodeFailure | None = None
    not_started: str = ""
    level: int = logging.ERROR


def _make_copy(
    src: Path, tmp: Path, dest: Path, argv: list[str], fmt: str, run_cmd: Runner
) -> _Made:
    """Encode ``src`` into ``tmp`` and move it onto ``dest``. Never raises.

    Runs on one of :func:`run_at_once`'s threads, so it shares nothing with the
    other files: its own temporary name, its own ffmpeg, its own answer.
    """
    run = run_cmd(argv)
    if run.ends_the_pass:
        # Not `ran`: a timeout means ffmpeg works and wedged on this input, which is
        # this file's failure and is handled below. Not `started`: a wrapper that
        # found no ffmpeg did start, and exits 127, which is no fault of any file.
        _safe_unlink(tmp)
        return _Made(not_started=run.summary, level=run.failure_level)
    if not run.ok or not tmp.exists():
        # Two DIFFERENT failures that must read differently:
        #  * not ok — ffmpeg said it failed (or wedged). `run` carries its exit
        #    code, argv and complete output, so the reason travels with the
        #    result into the report instead of only into the log.
        #  * ok but no temp — ffmpeg claimed success and wrote nothing. There is
        #    no error output to quote, so the *absence* is the finding; it
        #    usually means a bad argv (an unknown `-f` muxer) or a stub runner.
        stage = (
            ""
            if not run.ok
            else (
                f"{Path(argv[0]).name} reported success (exit 0) but wrote no "
                f"output file ({tmp.name}); the FLAC is untouched"
            )
        )
        log.error(
            "transcode to %s failed for %s: %s", fmt, src.name, stage or run.summary
        )
        _safe_unlink(tmp)
        return _Made(failure=TranscodeFailure(path=src, run=run, stage_error=stage))
    try:
        os.replace(tmp, dest)  # atomic move into place (same directory)
    except OSError as exc:
        reason = f"transcode succeeded but the atomic move into place failed: {exc}"
        log.error("could not move transcoded %s into place: %s", dest, exc)
        _safe_unlink(tmp)
        return _Made(failure=TranscodeFailure(path=src, stage_error=reason))
    return _Made(argv=tuple(run.argv) or tuple(argv), dest=dest)


def transcode_files(
    paths: Sequence[Path],
    *,
    fmt: str,
    mp3_vbr_quality: int = 0,
    opus_bitrate_kbps: int = OPUS_BITRATE_KBPS_DEFAULT,
    vorbis_quality: int = VORBIS_QUALITY_DEFAULT,
    aac_bitrate_kbps: int = AAC_BITRATE_KBPS_DEFAULT,
    binary: str = _FFMPEG_BINARY,
    runner: Runner | None = None,
) -> TranscodeResult:
    """Transcode each FLAC in ``paths`` to ``fmt`` (a sibling file); return a
    :class:`TranscodeResult`. Several files at once (:func:`run_at_once`), so
    ``runner`` is called from several threads; the result is in file order.

    Never raises. An unsupported ``fmt`` (e.g. "flac") is a clean no-op. A
    missing ``ffmpeg`` (or any failure to run it) aborts with ``error`` set,
    leaving every file untouched. A per-file failure leaves that FLAC in place
    and writes no output (the temp is discarded). On success each output is
    written atomically (``os.replace`` of a sibling temp), so the rip is never
    left with a half-written MP3/WAV. The source FLAC is always kept.
    """
    if fmt not in SUPPORTED_FORMATS:
        # "flac" or anything we don't transcode → nothing to do, cleanly.
        return TranscodeResult()
    refused = quality_problem(
        fmt, mp3_vbr_quality, opus_bitrate_kbps, vorbis_quality, aac_bitrate_kbps
    )
    if refused:
        log.error("transcode to %s refused: %s", fmt, refused)
        return TranscodeResult(error=refused)

    run_cmd = runner or _default_runner
    ext = _FORMAT_EXT[fmt]

    def make(src: Path) -> _Made:
        dest = src.with_suffix(f".{ext}")
        tmp = dest.with_name(transcode_temp_name(dest.name))
        argv = _build_argv(
            binary, src, tmp, fmt, mp3_vbr_quality, opus_bitrate_kbps,
            vorbis_quality, aac_bitrate_kbps,
        )  # fmt: skip
        return _make_copy(src, tmp, dest, argv, fmt, run_cmd)

    # Several at once (`at_once`, TASKS R469). ffmpeg that cannot start is a
    # problem with the whole pass, so then no further file is tried.
    done = [
        made
        for made in run_at_once(
            make, paths, stop_after=lambda made: bool(made.not_started)
        )
        if made is not None
    ]
    written = [made.dest for made in done if made.dest is not None]
    details = [made.failure for made in done if made.failure is not None]
    failures = [failure.path for failure in details]
    stopped = next((made for made in done if made.not_started), None)
    if stopped is not None:
        not_started = stopped.not_started
        log.log(
            stopped.level,
            "ffmpeg could not run (%s) — aborting the transcode to %s after %d file(s)",
            not_started,
            fmt,
            len(written),
        )
        return TranscodeResult(
            transcoded=len(written),
            error=f"{not_started} — cannot transcode to {fmt}",
            failures=tuple(failures),
            failure_details=tuple(details),
        )
    encoder_argv = next((made.argv for made in done if made.dest is not None), ())
    replaygain = None
    if fmt in REMEASURED_FORMATS and written:
        # Album figures only when every FLAC of the rip became a copy: an album
        # loudness over part of the album describes a different album. Opus and
        # Vorbis since the owner's "Do all" of 2026-12-05, each in its own tags.
        replaygain = mp3_replaygain.apply(
            written,
            whole_album=not failures,
            binary=binary,
            runner=runner,
            container=fmt,
        )
    if fmt == "mp3" and written:
        # After the ReplayGain retag, whose stream copy would turn a USLT frame
        # back into ffmpeg's TXXX one. A no-op for an MP3 with no lyrics.
        id3_lyrics.give_lyrics_frames(written)
    return TranscodeResult(
        transcoded=len(written),
        failures=tuple(failures),
        failure_details=tuple(details),
        replaygain=replaygain,
        encoder_argv=encoder_argv,
    )


def transcode_formats(
    paths: Sequence[Path],
    *,
    fmts: Sequence[str],
    mp3_vbr_quality: int = 0,
    opus_bitrate_kbps: int = OPUS_BITRATE_KBPS_DEFAULT,
    vorbis_quality: int = VORBIS_QUALITY_DEFAULT,
    aac_bitrate_kbps: int = AAC_BITRATE_KBPS_DEFAULT,
    already_made: Sequence[str] = (),
    binary: str = _FFMPEG_BINARY,
    runner: Runner | None = None,
) -> tuple[tuple[str, TranscodeResult], ...]:
    """Several formats in one rip (TASKS R216): each of ``fmts``, in turn.

    Every format is made from the same FLAC masters by :func:`transcode_files`,
    one format after another (each already works on several files at once), and
    each keeps its own result, so one format failing says so without hiding the
    others. Never raises; an unknown name is its own clean no-op.

    ``already_made`` names the formats this rip made before (the Output
    format's). A format whose files would overwrite those, or an earlier one in
    ``fmts`` (:func:`extension_clash`), is not encoded: its result carries the
    reason, and the files already there are kept.
    """
    results: list[tuple[str, TranscodeResult]] = []
    made: list[str] = list(already_made)
    for fmt in fmts:
        clash = extension_clash(fmt, made)
        if clash:
            reason = (
                f"{fmt} would write the same .{_FORMAT_EXT[fmt]} files as {clash}, "
                f"which this rip already made; not made, so the {clash} files "
                "are kept"
            )
            log.error("transcode to %s refused: %s", fmt, reason)
            results.append((fmt, TranscodeResult(error=reason)))
            continue
        made.append(fmt)
        results.append(
            (
                fmt,
                transcode_files(
                    paths,
                    fmt=fmt,
                    mp3_vbr_quality=mp3_vbr_quality,
                    opus_bitrate_kbps=opus_bitrate_kbps,
                    vorbis_quality=vorbis_quality,
                    aac_bitrate_kbps=aac_bitrate_kbps,
                    binary=binary,
                    runner=runner,
                ),
            )
        )
    return tuple(results)


# --- The other files derived from the master (TASKS R201, R203, R205) --------
#
# Each is a NEW file made from the kept FLACs, through the same encoder and the
# same temp-then-rename as the format copies above, so the master is never
# written and a failure leaves nothing half-made. What decides WHEN each is made
# lives in `derived_extras.py`; only the encode is here (Critical rule #4).

#: A whole album encodes in well under a minute; the bound only stops a wedge.
_IMAGE_TIMEOUT_S: float = 1800.0
_image_runner: ToolRunner = make_runner(
    timeout_s=_IMAGE_TIMEOUT_S,
    tool="ffmpeg",
    code="transcode.image_failed",
    where="adapters.transcode.derive_disc_image",
)
#: Track-level tags an image of the whole disc must not carry from track 1:
#: they would name one track for all of them. Album tags stay. (ffmpeg's own
#: names for TITLE and TRACKNUMBER; an empty value deletes, case-insensitively.)
_IMAGE_TRACK_TAGS: tuple[str, ...] = (
    "title",
    "track",
    "ISRC",
    "MUSICBRAINZ_TRACKID",
    "MUSICBRAINZ_RELEASETRACKID",
    "REPLAYGAIN_TRACK_GAIN",
    "REPLAYGAIN_TRACK_PEAK",
    "REPLAYGAIN_TRACK_RANGE",
    "R128_TRACK_GAIN",
)
#: ffmpeg's CD de-emphasis (the Red Book 50/15 µs shelf), undoing the treble
#: boost; dithered to 16 bits, since the filter's output is no longer whole
#: 16-bit samples and a playback copy is for players that expect CD format.
DEEMPHASIS_FILTER: str = (
    "aemphasis=mode=reproduction:type=cd,aresample=osf=s16:dither_method=triangular"
)
#: The tag each de-emphasised copy carries, so it can never pass for the master.
DEEMPHASIS_TAG: str = (
    "PLATTERPUS_DERIVED=de-emphasised playback copy (ffmpeg aemphasis, CD); "
    "the master FLAC keeps the disc's pre-emphasised audio"
)
#: The longest excerpt `derive_excerpt` makes, and the latest start it accepts
#: (a CD is under 80 minutes; an image under 100).
EXCERPT_MAX_SECONDS: float = 60.0
_EXCERPT_MAX_START_S: float = 100 * 60.0


@dataclass(frozen=True)
class DerivedFile:
    """One derived file written, or why not (with ffmpeg's own words)."""

    path: Path
    run: ToolRun | None = None
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    def to_json(self) -> DerivedFileBlock:
        return {
            "path": str(self.path),
            "error": self.error or None,
            "run": self.run.to_json() if self.run is not None else None,
        }


def _write_derived(
    argv: list[str], tmp: Path, dest: Path, runner: ToolRunner
) -> DerivedFile:
    """Run one encode into ``tmp`` and move it onto ``dest``; never raises."""
    run = runner(argv)
    if not run.ok or not tmp.exists():
        _safe_unlink(tmp)
        error = run.summary if not run.ok else "ffmpeg reported success, wrote nothing"
        log.log(run.failure_level, "could not write %s: %s", dest.name, error)
        return DerivedFile(path=dest, run=run, error=error)
    try:
        os.replace(tmp, dest)
    except OSError as exc:
        _safe_unlink(tmp)
        log.error("could not move %s into place: %s", dest, exc)
        return DerivedFile(path=dest, run=run, error=f"the move into place: {exc}")
    return DerivedFile(path=dest, run=run)


def disc_image_argv(
    sources: Sequence[Path],
    tmp: Path,
    *,
    cue_sheet: str = "",
    binary: str = _FFMPEG_BINARY,
) -> list[str]:
    """The ffmpeg argv joining ``sources`` sample for sample into one FLAC.

    The ``concat`` filter decodes each file and passes its samples on unchanged
    (every input is CD audio, so nothing is resampled; the image's PCM is checked
    against the sources afterwards, ``disc_image.py``). Album tags and the cover
    come from the first file; the track tags in :data:`_IMAGE_TRACK_TAGS` are
    deleted. ``cue_sheet`` non-empty embeds it as the ``CUESHEET`` tag.
    """
    argv = [binary, "-nostdin", "-y"]
    for src in sources:
        argv += ["-i", str(src)]
    pads = "".join(f"[{n}:a]" for n in range(len(sources)))
    argv += ["-filter_complex", f"{pads}concat=n={len(sources)}:v=0:a=1[image]"]
    # The joined audio, the cover when track 1 has one, and track 1's tags.
    argv += ["-map", "[image]", "-map", "0:v?", "-map_metadata", "0"]
    for tag in _IMAGE_TRACK_TAGS:
        argv += ["-metadata", f"{tag}="]
    if cue_sheet:
        argv += ["-metadata", f"CUESHEET={cue_sheet}"]
    return argv + [
        "-c:a", "flac", "-compression_level", "8", "-sample_fmt", "s16",
        "-c:v", "copy", "-f", "flac", str(tmp),
    ]  # fmt: skip


def derive_disc_image(
    sources: Sequence[Path],
    dest: Path,
    *,
    cue_sheet: str = "",
    binary: str = _FFMPEG_BINARY,
    runner: Runner | None = None,
) -> DerivedFile:
    """Write the whole-disc image of ``sources`` to ``dest`` (TASKS R201)."""
    if not sources:
        return DerivedFile(path=dest, error="no track files to join")
    tmp = dest.with_name(transcode_temp_name(dest.name))
    argv = disc_image_argv(sources, tmp, cue_sheet=cue_sheet, binary=binary)
    return _write_derived(argv, tmp, dest, runner or _image_runner)


def derive_deemphasised(
    pairs: Sequence[tuple[Path, Path]],
    *,
    binary: str = _FFMPEG_BINARY,
    runner: Runner | None = None,
) -> tuple[DerivedFile, ...]:
    """De-emphasise each ``(master, copy)`` into ``copy`` (TASKS R203).

    The master is only read. The copy drops the master's loudness tags, which
    describe the pre-emphasised audio, and carries :data:`DEEMPHASIS_TAG`.
    """
    run_cmd = runner or _default_runner
    written: list[DerivedFile] = []
    for src, dest in pairs:
        tmp = dest.with_name(transcode_temp_name(dest.name))
        argv = [
            binary, "-nostdin", "-y", "-i", str(src),
            "-map", "0:a", "-map", "0:v?", "-map_metadata", "0",
            *mp3_replaygain.drop_args(),
            "-metadata", DEEMPHASIS_TAG,
            "-af", DEEMPHASIS_FILTER,
            "-c:a", "flac", "-compression_level", "8",
            "-c:v", "copy", "-f", "flac", str(tmp),
        ]  # fmt: skip
        written.append(_write_derived(argv, tmp, dest, run_cmd))
    return tuple(written)


def derive_excerpt(
    src: Path,
    dest: Path,
    *,
    start_seconds: float,
    seconds: float,
    binary: str = _FFMPEG_BINARY,
    runner: Runner | None = None,
) -> DerivedFile:
    """A short WAV of ``src`` from ``start_seconds``, to play (TASKS R205).

    The range is checked here, at the argv: a start before 0 or past any disc,
    or a length outside (0, :data:`EXCERPT_MAX_SECONDS`], is refused.
    """
    if not 0.0 <= start_seconds <= _EXCERPT_MAX_START_S:
        return DerivedFile(path=dest, error=f"start {start_seconds!r} s out of range")
    if not 0.0 < seconds <= EXCERPT_MAX_SECONDS:
        return DerivedFile(path=dest, error=f"length {seconds!r} s out of range")
    tmp = dest.with_name(transcode_temp_name(dest.name))
    argv = [
        binary, "-nostdin", "-y",
        "-ss", f"{start_seconds:.3f}", "-t", f"{seconds:.3f}", "-i", str(src),
        "-map", "0:a", "-c:a", "pcm_s16le", "-f", "wav", str(tmp),
    ]  # fmt: skip
    return _write_derived(argv, tmp, dest, runner or _default_runner)
