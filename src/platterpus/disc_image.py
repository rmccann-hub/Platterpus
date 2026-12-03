# SPDX-License-Identifier: GPL-3.0-only
"""Make a rip's whole-disc image with its single-file cue, and prove it (TASKS R201).

**What this does, in order.** Every step can refuse, and a refusal is a result
with its reason, never an exception and never a half-made image:

1. **Is there a whole disc to image?** Only a rip that finished (cyanrip's
   ``Rip completed:`` footer) and read every track: an image of three tracks of
   fourteen would be a different disc.
2. **The cue.** cyanrip's own per-track cue for the rip, moved to one file by
   :mod:`platterpus.disc_image_cue`, with each file's length read from its own
   FLAC header (:func:`platterpus.checksums.flac_total_samples`, no tool). Each
   track start is compared with the rip log's TOC (``Start LSN``); a
   disagreement is recorded, since the image follows the files and the files
   should follow the TOC.
3. **The image**, written by the one transcode adapter
   (:func:`platterpus.adapters.transcode.derive_disc_image`, Critical rule #4):
   the kept FLACs joined sample for sample, the cue inside it as its
   ``CUESHEET`` tag when the chosen style says so.
4. **The proof.** The image's decoded PCM is hashed and compared with the kept
   FLACs' PCM hashed end to end as one stream
   (:func:`platterpus.adapters.derived_verify.pcm_digest_of_files`). Equal means
   the image holds exactly the audio of the tracks AccurateRip and CTDB judged,
   so their verdicts are the image's: an image cannot match AccurateRip where its
   tracks did not, and CTDB's checksum is over exactly this stream. An image
   that does not match is deleted, with its cue, and the mismatch said: a wrong
   image kept beside right tracks is the one outcome worse than none.
5. **The separate cue** (``.cue`` beside the image) when the style says so,
   written atomically.

**Where it goes.** ``Disc image/`` inside the album folder, named after the rip
log. A subfolder, because every step that falls back to a folder scan reads the
album folder's own ``*.flac`` without recursing (``rip_files``): an image beside
the tracks would be read as a fifteenth track by any of them.

Qt-free; called on the post-rip daemon. Never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus import disc_image_cue
from platterpus.adapters import derived_verify, transcode
from platterpus.atomic_write import atomic_write_text
from platterpus.checksums import flac_total_samples
from platterpus.derived_extras_blocks import DiscImageBlock

log = logging.getLogger(__name__)

#: The album folder's subfolder the image and its cue are written into.
IMAGE_FOLDER: Final[str] = "Disc image"
#: Names stay under the usual 255-byte limit with room for the temp suffix.
_NAME_BYTES: Final[int] = 200

#: The kinds of outcome, as the report names them.
BUILT: Final[str] = "built"
REFUSED: Final[str] = "refused"
FAILED: Final[str] = "failed"
MISMATCH: Final[str] = "mismatch"

#: Injected for tests: path -> samples per channel (None when unreadable).
SampleCounter = Callable[[Path], "int | None"]
#: Injected for tests: files -> the SHA-256 of their PCM end to end (or None).
PcmDigester = Callable[[Sequence[Path]], "str | None"]


@dataclass(frozen=True)
class DiscImageResult:
    """What became of the image (report ``derived_extras.disc_image``)."""

    style: str
    outcome: str
    reason: str = ""
    image: Path | None = None
    cue: Path | None = None
    tracks: int = 0
    total_frames: int = 0
    #: Tracks whose start in the image is not where the rip log's TOC puts it.
    log_disagrees: tuple[int, ...] = ()
    #: True / False when the PCM was compared; None when it could not be.
    pcm_matches_tracks: bool | None = None
    encode: transcode.DerivedFile | None = None
    notes: tuple[str, ...] = field(default=())

    def sentence(self) -> str:
        """The rip log view's line: status by symbol and word, never colour."""
        if self.outcome == BUILT:
            where = self.image.name if self.image else "the image"
            proof = (
                "its audio is the kept tracks' audio, sample for sample"
                if self.pcm_matches_tracks
                else "its audio could not be compared with the tracks"
            )
            mark = "✓" if self.pcm_matches_tracks else "⚠"
            return f"{mark} Disc image: {where} written, {proof}."
        if self.outcome == MISMATCH:
            return (
                "⚠ Disc image: NOT kept. Its audio differed from the kept tracks, "
                "so it was deleted; the track files are unaffected."
            )
        return f"⚠ Disc image: not made ({self.reason})."

    def to_json(self) -> DiscImageBlock:
        return {
            "style": self.style,
            "outcome": self.outcome,
            "reason": self.reason or None,
            "image": self.image.name if self.image else None,
            "cue": self.cue.name if self.cue else None,
            "folder": IMAGE_FOLDER,
            "tracks": self.tracks,
            "total_frames": self.total_frames,
            "log_disagrees": list(self.log_disagrees),
            "pcm_matches_tracks": self.pcm_matches_tracks,
            "verdicts_carry_over": bool(self.pcm_matches_tracks),
            "encode": self.encode.to_json() if self.encode else None,
            "notes": list(self.notes),
        }


def _short(stem: str) -> str:
    """``stem`` cut to :data:`_NAME_BYTES` UTF-8 bytes on a character boundary."""
    data = stem.encode("utf-8")[:_NAME_BYTES]
    return data.decode("utf-8", "ignore").rstrip() or "disc"


def _whole_disc_refusal(rip_log: object) -> str:
    """Why this rip is not a whole disc to image, or "" when it is."""
    if getattr(rip_log, "rip_completed", None) is not True:
        return "the rip did not finish, so there is no whole disc to image"
    if getattr(rip_log, "tracks_to_rip_numbers", None) is not None:
        return "only some tracks were ripped; an image is of the whole disc"
    return ""


def build_disc_image(
    masters: Sequence[Path],
    rip_log: object,
    log_file: Path,
    *,
    style: str,
    runner: transcode.Runner | None = None,
    samples_of: SampleCounter = flac_total_samples,
    digest_of: PcmDigester | None = None,
) -> DiscImageResult:
    """Make and prove the image of ``masters``, per ``style``. Never raises."""
    if style not in disc_image_cue.CUE_STYLES or style == disc_image_cue.STYLE_OFF:
        return DiscImageResult(style, REFUSED, f"no image style {style!r}")
    try:
        return _build(masters, rip_log, log_file, style, runner, samples_of, digest_of)
    except OSError as exc:  # a folder we could not make, a cue we could not read
        log.error("disc image: %s", exc)
        return DiscImageResult(style, FAILED, f"{type(exc).__name__}: {exc}")


def _build(
    masters: Sequence[Path],
    rip_log: object,
    log_file: Path,
    style: str,
    runner: transcode.Runner | None,
    samples_of: SampleCounter,
    digest_of: PcmDigester | None,
) -> DiscImageResult:
    refusal = _whole_disc_refusal(rip_log) or ("" if masters else "no track files")
    if refusal:
        return DiscImageResult(style, REFUSED, refusal)
    cue_source = log_file.with_suffix(".cue")
    if not cue_source.is_file():
        return DiscImageResult(
            style, REFUSED, f"the rip wrote no cue ({cue_source.name})"
        )
    files: list[disc_image_cue.ImageFile] = []
    for path in masters:
        samples = samples_of(path)
        if samples is None:
            return DiscImageResult(
                style, REFUSED, f"{path.name} has no readable length"
            )
        files.append(disc_image_cue.ImageFile(path.name, samples))
    folder = log_file.parent / IMAGE_FOLDER
    stem = _short(log_file.stem)
    image = folder / f"{stem}.flac"
    cue = disc_image_cue.single_file_cue(
        cue_source.read_text(encoding="utf-8", errors="replace"), files, image.name
    )
    if not cue.ok:
        return DiscImageResult(style, REFUSED, cue.reason)
    starts = tuple(
        (track.number, track.start_sector)
        for track in getattr(rip_log, "tracks", ()) or ()
        if isinstance(getattr(track, "start_sector", None), int)
    )
    disagrees = disc_image_cue.disagreements_with_log(cue.index01, starts)
    folder.mkdir(exist_ok=True)
    embed = style in (disc_image_cue.STYLE_EMBEDDED, disc_image_cue.STYLE_BOTH)
    encode = transcode.derive_disc_image(
        masters, image, cue_sheet=cue.text if embed else "", runner=runner
    )
    tracks, frames = len(cue.index01), cue.total_frames
    if not encode.ok:
        return DiscImageResult(
            style,
            FAILED,
            encode.error,
            encode=encode,
            log_disagrees=disagrees,
            tracks=tracks,
            total_frames=frames,
        )
    digest = digest_of or derived_verify.pcm_digest_of_files
    ours, theirs = digest([image]), digest(list(masters))
    matches = None if ours is None or theirs is None else ours == theirs
    if matches is False:
        log.error("disc image %s differs from its tracks; deleting it", image)
        image.unlink(missing_ok=True)
        (folder / f"{stem}.cue").unlink(missing_ok=True)  # an earlier run's cue
        return DiscImageResult(
            style, MISMATCH, "the image's audio differed from the kept tracks",
            encode=encode, log_disagrees=disagrees, pcm_matches_tracks=False,
            tracks=tracks, total_frames=frames,
        )  # fmt: skip
    cue_path: Path | None = None
    if style in (disc_image_cue.STYLE_SEPARATE, disc_image_cue.STYLE_BOTH):
        cue_path = folder / f"{stem}.cue"
        atomic_write_text(cue_path, cue.text)
    notes = (
        ()
        if not disagrees
        else (
            "the rip log's TOC places track(s) "
            + ", ".join(str(n) for n in disagrees)
            + " elsewhere; the image follows the track files",
        )
    )
    log.info("disc image written: %s (PCM matches tracks: %s)", image, matches)
    return DiscImageResult(
        style, BUILT, image=image, cue=cue_path, encode=encode,
        log_disagrees=disagrees, pcm_matches_tracks=matches, notes=notes,
        tracks=tracks, total_frames=frames,
    )  # fmt: skip
