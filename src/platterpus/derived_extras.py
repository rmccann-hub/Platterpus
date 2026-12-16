# SPDX-License-Identifier: GPL-3.0-only
"""The post-rip step after the format copy: HDCD, copies, an image, more formats.

Three things made from, or asked of, the kept FLACs once every other post-rip
step that writes them has finished (tagging, cover art, the format copy). Each is
optional, each is a separate result, and none of them writes the master
(Critical rule #4):

* **HDCD** (TASKS R202, ``adapters/hdcd_detect.py``): whether the disc carries
  HDCD codes, asked of each FLAC and never decoded into it. On by default
  (``Config.hdcd_check_after_rip``): a second per track, and a fact about the
  disc the report should carry.
* **A de-emphasised playback copy** (TASKS R203): a pre-emphasised disc's tracks
  hold a treble boost the player is meant to undo, and most players never do;
  the master keeps it (``-W``, so AccurateRip can verify it). So the album is
  copied into ``De-emphasised/``: each flagged track through ffmpeg's CD
  de-emphasis, each unflagged track copied as it is, so the folder is the whole
  album to play. Only when the rip kept the emphasis (``-W`` without ``-E``,
  ``cue_emphasis.emphasis_handling``): de-emphasising audio cyanrip already
  de-emphasised would cut the treble twice. On by default
  (``Config.deemphasised_copy``), and it does nothing on a disc with no flagged
  track, which is nearly every disc.

  *Why ffmpeg's filter and not cyanrip's ``-E``* (our round 44 lap 2 S24 said
  "through ``-E``"; TASKS R203 says the transcode adapter, and the row wins):
  ``-E`` de-emphasises *while reading*, so it could only make the copy by
  reading the disc a second time, and it writes cyanrip's output, which is the
  master. A copy derived from the kept FLAC needs no second read, leaves the
  master as ripped, and goes through the one adapter every derived file uses.
* **A whole-disc image with its single-file cue** (TASKS R201,
  ``disc_image.py``): off by default (``Config.disc_image``).
* **More formats beside the Output format's** (TASKS R216,
  ``extra_formats.py``): none by default (``Config.extra_output_formats``).
* **An M3U playlist for each format made** (TASKS R218, ``playlist.py``), last,
  once every copy exists: off by default (``Config.m3u_playlist``).

Qt-free. Run on the post-rip daemon thread (``MainWindow``'s post-rip work);
never raises.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus import (
    cue_emphasis,
    disc_image,
    disc_image_cue,
    extra_formats,
    playlist,
)
from platterpus.adapters import hdcd_detect, transcode
from platterpus.derived_extras_blocks import DeemphasisBlock, DerivedExtrasBlock

log = logging.getLogger(__name__)

#: The album folder's subfolder the playback copy goes into. A subfolder for the
#: reason ``disc_image.IMAGE_FOLDER`` gives: a folder scan of the album must not
#: read the copies as tracks.
DEEMPHASIS_FOLDER: Final[str] = "De-emphasised"

#: What became of the de-emphasised copy, as the report names it.
DEEMPH_MADE: Final[str] = "made"
DEEMPH_NO_PREEMPHASIS: Final[str] = "no_preemphasis"
DEEMPH_MASTER_ALREADY: Final[str] = "master_already_deemphasised"
DEEMPH_NOT_DETERMINED: Final[str] = "not_determined"
DEEMPH_FAILED: Final[str] = "failed"


@dataclass(frozen=True)
class ExtrasPlan:
    """What the step was asked to do, frozen at the rip's finish."""

    hdcd: bool = True
    deemphasised_copy: bool = True
    #: The image's cue style (``disc_image_cue.CUE_STYLES``); ``""`` makes no image.
    disc_image: str = ""
    #: ``cue_emphasis.emphasis_handling`` of the rip's argv(s).
    emphasis_handling: str = cue_emphasis.NOT_DETERMINED
    #: The formats made beside the Output format's (``extra_formats``), frozen
    #: with the MP3 quality, so a CTDB repair re-makes the same copies.
    formats: tuple[str, ...] = ()
    mp3_vbr_quality: int = 0
    opus_bitrate_kbps: int = transcode.OPUS_BITRATE_KBPS_DEFAULT
    vorbis_quality: int = transcode.VORBIS_QUALITY_DEFAULT
    aac_bitrate_kbps: int = transcode.AAC_BITRATE_KBPS_DEFAULT
    #: Write an M3U playlist for the FLACs and each format made (TASKS R218);
    #: ``primary_format`` is the Output format, whose copies get one too.
    playlist: bool = False
    primary_format: str = "flac"

    @property
    def any(self) -> bool:
        return (
            self.hdcd
            or self.deemphasised_copy
            or bool(self.disc_image)
            or bool(self.formats)
            or self.playlist
        )


def plan_from_config(config: object, emphasis_handling: str) -> ExtrasPlan:
    """The plan for one rip from the (already validated) settings."""
    style = str(getattr(config, "disc_image", "") or "")
    wanted = style in disc_image_cue.CUE_STYLES and style != disc_image_cue.STYLE_OFF
    return ExtrasPlan(
        hdcd=bool(getattr(config, "hdcd_check_after_rip", True)),
        deemphasised_copy=bool(getattr(config, "deemphasised_copy", True)),
        disc_image=style if wanted else "",
        emphasis_handling=emphasis_handling,
        formats=extra_formats.formats_to_make(
            str(getattr(config, "output_format", "flac") or "flac"),
            str(getattr(config, "extra_output_formats", "") or ""),
        ),
        mp3_vbr_quality=int(getattr(config, "mp3_vbr_quality", 0) or 0),
        opus_bitrate_kbps=int(
            getattr(config, "opus_bitrate_kbps", transcode.OPUS_BITRATE_KBPS_DEFAULT)
        ),
        vorbis_quality=int(
            getattr(config, "vorbis_quality", transcode.VORBIS_QUALITY_DEFAULT)
        ),
        aac_bitrate_kbps=int(
            getattr(config, "aac_bitrate_kbps", transcode.AAC_BITRATE_KBPS_DEFAULT)
        ),
        playlist=bool(getattr(config, "m3u_playlist", False)),
        primary_format=str(getattr(config, "output_format", "flac") or "flac"),
    )


@dataclass(frozen=True)
class DeemphasisResult:
    """What became of the de-emphasised copy (report ``derived_extras.deemphasis``)."""

    outcome: str
    flagged: tuple[str, ...] = ()
    copied_unchanged: tuple[str, ...] = ()
    #: Tracks whose ``Preemphasis:`` row the log did not state.
    not_stated: tuple[str, ...] = ()
    files: tuple[transcode.DerivedFile, ...] = field(default=())
    reason: str = ""

    def sentence(self) -> str:
        if self.outcome == DEEMPH_MADE:
            return (
                f"✓ De-emphasised copy: {len(self.flagged)} pre-emphasised track(s) "
                f"de-emphasised into {DEEMPHASIS_FOLDER}/ for playback; the FLAC "
                "masters keep the disc's audio as ripped."
            )
        if self.outcome == DEEMPH_NO_PREEMPHASIS:
            return ""  # nearly every disc: nothing worth a line
        return f"⚠ De-emphasised copy: not made ({self.reason})."

    def to_json(self) -> DeemphasisBlock:
        return {
            "outcome": self.outcome,
            "folder": DEEMPHASIS_FOLDER,
            "flagged": list(self.flagged),
            "copied_unchanged": list(self.copied_unchanged),
            "preemphasis_not_stated": list(self.not_stated),
            "filter": transcode.DEEMPHASIS_FILTER,
            "reason": self.reason or None,
            "files": [f.to_json() for f in self.files if not f.ok],
        }


def _flags_by_file(masters: Sequence[Path], rip_log: object) -> dict[Path, bool | None]:
    """Each master's ``Preemphasis`` flag from the rip log, matched by file name."""
    by_name: dict[str, bool | None] = {}
    for track in getattr(rip_log, "tracks", ()) or ():
        name = Path(str(getattr(track, "filename", "") or "")).name
        if name:
            by_name[name] = getattr(track, "pre_emphasis", None)
    return {path: by_name.get(path.name) for path in masters}


def make_deemphasised_copy(
    masters: Sequence[Path],
    rip_log: object,
    handling: str,
    *,
    runner: transcode.Runner | None = None,
) -> DeemphasisResult:
    """The playback copy of a pre-emphasised disc, or why there is none."""
    flags = _flags_by_file(masters, rip_log)
    flagged = tuple(p.name for p, flag in flags.items() if flag is True)
    not_stated = tuple(p.name for p, flag in flags.items() if flag is None)
    if not flagged:
        return DeemphasisResult(DEEMPH_NO_PREEMPHASIS, not_stated=not_stated)
    if handling == cue_emphasis.REMOVED:
        return DeemphasisResult(
            DEEMPH_MASTER_ALREADY, flagged, not_stated=not_stated,
            reason="cyanrip already de-emphasised these tracks while ripping",
        )  # fmt: skip
    if handling != cue_emphasis.KEPT:
        return DeemphasisResult(
            DEEMPH_NOT_DETERMINED, flagged, not_stated=not_stated,
            reason="the rip's command line does not say whether cyanrip kept "
            "the emphasis, so a copy might de-emphasise twice",
        )  # fmt: skip
    folder = masters[0].parent / DEEMPHASIS_FOLDER
    try:
        folder.mkdir(exist_ok=True)
        unchanged: list[str] = []
        for path, flag in flags.items():
            if flag is not True:
                shutil.copy2(path, folder / path.name)
                unchanged.append(path.name)
    except OSError as exc:
        log.error("de-emphasised copy: %s", exc)
        return DeemphasisResult(DEEMPH_FAILED, flagged, reason=str(exc))
    pairs = [(p, folder / p.name) for p, flag in flags.items() if flag is True]
    files = transcode.derive_deemphasised(pairs, runner=runner)
    failed = [f for f in files if not f.ok]
    return DeemphasisResult(
        DEEMPH_FAILED if failed else DEEMPH_MADE,
        flagged,
        tuple(unchanged),
        not_stated,
        files,
        reason=f"{len(failed)} track(s) failed: {failed[0].error}" if failed else "",
    )


@dataclass(frozen=True)
class ExtrasResult:
    """The step's results (report ``derived_extras``); None or empty where not asked."""

    hdcd: hdcd_detect.HdcdReport | None = None
    deemphasis: DeemphasisResult | None = None
    disc_image: disc_image.DiscImageResult | None = None
    #: One per extra format asked for (TASKS R216); empty when none was.
    formats: tuple[extra_formats.ExtraFormatResult, ...] = ()
    #: The playlists (TASKS R218); None when not asked for.
    playlists: playlist.PlaylistResult | None = None
    #: Set only when the step itself failed unexpectedly (a defect, logged).
    failed: str = ""

    def lines(self) -> tuple[str, ...]:
        """The lines for the rip's log view, in the order the steps ran."""
        if self.failed:
            return (
                f"⚠ HDCD check, copies, image and formats: failed ({self.failed}).",
            )
        parts = (
            self.hdcd, self.deemphasis, self.disc_image, *self.formats,
            self.playlists,
        )  # fmt: skip
        return tuple(text for part in parts if part and (text := part.sentence()))

    def to_json(self) -> DerivedExtrasBlock:
        return {
            "failed": self.failed or None,
            "hdcd": self.hdcd.to_json() if self.hdcd else None,
            "deemphasis": self.deemphasis.to_json() if self.deemphasis else None,
            "disc_image": self.disc_image.to_json() if self.disc_image else None,
            "formats": [f.to_json() for f in self.formats] if self.formats else None,
            "playlists": self.playlists.to_json() if self.playlists else None,
        }


def run_extras(
    plan: ExtrasPlan,
    masters: Sequence[Path],
    rip_log: object,
    log_file: Path | None,
    *,
    runner: transcode.Runner | None = None,
) -> ExtrasResult:
    """Run what ``plan`` asks for over ``masters``; each part guards itself."""
    hdcd = hdcd_detect.detect_hdcd(masters, runner=runner) if plan.hdcd else None
    deemph = None
    if plan.deemphasised_copy and masters:
        deemph = make_deemphasised_copy(
            masters, rip_log, plan.emphasis_handling, runner=runner
        )
    image = None
    if plan.disc_image:
        if log_file is None:
            image = disc_image.DiscImageResult(
                plan.disc_image, disc_image.REFUSED, "the rip log was not found"
            )
        else:
            image = disc_image.build_disc_image(
                masters, rip_log, log_file, style=plan.disc_image, runner=runner
            )
    formats = extra_formats.make_extra_formats(
        plan.formats,
        masters,
        mp3_vbr_quality=plan.mp3_vbr_quality,
        opus_bitrate_kbps=plan.opus_bitrate_kbps,
        vorbis_quality=plan.vorbis_quality,
        aac_bitrate_kbps=plan.aac_bitrate_kbps,
        primary=plan.primary_format,
        runner=runner,
    )
    lists = None
    if plan.playlist:
        # Last, so every copy it lists exists: the FLACs, the Output format's
        # copies (made before this step) and each extra format's.
        made = ["flac", plan.primary_format, *plan.formats]
        lists = playlist.write_playlists(
            masters,
            [f for f in made if f == "flac" or f in transcode.SUPPORTED_FORMATS],
        )
    return ExtrasResult(
        hdcd=hdcd, deemphasis=deemph, disc_image=image, formats=formats,
        playlists=lists,
    )  # fmt: skip


def run_extras_guarded(
    plan: ExtrasPlan,
    masters: Sequence[Path],
    rip_log: object,
    log_file: Path | None,
    *,
    runner: transcode.Runner | None = None,
) -> ExtrasResult:
    """:func:`run_extras` for a daemon thread: a defect here becomes a result.

    The parts already never raise; this is the floor under a bug in them, so the
    post-rip thread still reaches the steps after it and the report says so.
    """
    try:
        return run_extras(plan, masters, rip_log, log_file, runner=runner)
    except Exception as exc:  # noqa: BLE001 — a post-rip step must never kill the thread
        log.exception("the post-rip HDCD / copy / image step failed unexpectedly")
        return ExtrasResult(failed=f"{type(exc).__name__}: {exc}")
