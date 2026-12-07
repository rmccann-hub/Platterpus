# SPDX-License-Identifier: GPL-3.0-only
"""A size limit for the cover art embedded in each track (TASKS R210).

**Why this exists.** The Cover Art Archive's ``/front`` image is the original
upload, and some are scans of 3000 pixels or more and several megabytes. Embedding
it copies those megabytes into every track of the album, and some players and car
stereos refuse a picture that large or show nothing. dBpoweramp and EZ CD Audio
Converter both offer a size limit for the embedded picture (``docs/eac-parity.md``
Part H, item 19). Settings → *Embedded cover art size* sets one here
(``Config.cover_art_max_px``; ``0``, the default, embeds the image as found).

**What is resized, and what is never touched.** Only the copy embedded in the
tracks. The ``cover.<ext>`` saved beside them, when the Cover art setting saves
one, stays the full-size original: that file is the archive's copy of the art,
and a limit is a convenience for players. An image already within the limit, one
Qt cannot decode, or a limit of ``0`` is embedded exactly as found, byte for byte.

**How.** Qt's ``QImage`` (PySide6, already a dependency, so nothing new in
``DEPENDENCIES.md``) decodes the bytes, scales the longer side down to the limit
keeping the shape, with smooth filtering, and encodes a JPEG (quality
:data:`JPEG_QUALITY`) or, for a PNG, a PNG, so a transparent PNG keeps its
transparency. ``QImage`` is safe to use off the GUI thread (unlike ``QPixmap``),
and every caller runs on the post-rip daemon thread
(``MainWindow._run_post_rip_work``), so resizing a large scan never freezes the
window.

Pure apart from the one file :func:`embed_source` writes. Never raises: a resize
that fails falls back to embedding the original, with a log line saying why.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter

log = logging.getLogger(__name__)

#: JPEG quality for a resized cover: high enough that the scaling, not the
#: compression, decides what is lost (dBpoweramp's default is in this range).
JPEG_QUALITY: Final[int] = 90

#: The sizes Settings → *Embedded cover art size* offers: ``(label, pixels)``,
#: ``0`` first and the default. Each is inside ``settings_validation``'s range
#: (``tests/test_cover_resize.py`` holds them to it). 500 and 600 are what car
#: stereos and older players commonly take; 1000 to 1500 suit a phone or a TV.
SIZE_CHOICES: Final[tuple[tuple[str, int], ...]] = (
    ("As found — embed the image unchanged (default)", 0),
    ("500 pixels — car stereos and older players", 500),
    ("600 pixels — car stereos and older players", 600),
    ("800 pixels — small screens", 800),
    ("1000 pixels — phones and tablets", 1000),
    ("1200 pixels — phones and tablets", 1200),
    ("1500 pixels — large screens", 1500),
    ("2000 pixels — large screens", 2000),
)

#: The hidden file a resized copy is written to, beside the full-size image,
#: while it is embedded; removed afterwards (:func:`discard_embed_source`).
_EMBED_STEM: Final[str] = ".platterpus-embed-cover"


@dataclass(frozen=True)
class FittedImage:
    """What :func:`fit_for_embed` decided for one image.

    ``data`` holds the resized image's bytes, or ``None`` when the original is to
    be embedded unchanged; ``extension`` is the resized file's (``.jpg`` or
    ``.png``). ``original`` and ``size`` are ``(width, height)`` in pixels, or
    ``None`` when the image could not be decoded. ``reason`` is a short code:
    ``resized``, ``no-limit``, ``within-limit``, ``not-decoded`` or
    ``encode-failed``.
    """

    data: bytes | None
    extension: str
    original: tuple[int, int] | None
    size: tuple[int, int] | None
    reason: str

    def summary(self) -> str:
        """``"3000×3000 to 1000×1000"`` for a resize; ``""`` otherwise."""
        if self.data is None or self.original is None or self.size is None:
            return ""
        (ow, oh), (nw, nh) = self.original, self.size
        return f"{ow}×{oh} to {nw}×{nh}"


def fit_for_embed(data: bytes, max_px: int) -> FittedImage:
    """Shrink ``data`` so neither side exceeds ``max_px``; never enlarges.

    ``max_px`` of ``0`` (or less) is no limit. Never raises.
    """
    if max_px <= 0:
        return FittedImage(None, "", None, None, "no-limit")
    image = QImage.fromData(data)
    if image.isNull():
        log.warning(
            "cover art: Qt could not decode the image (%d bytes), so it is "
            "embedded as found, without the %d px limit",
            len(data),
            max_px,
        )
        return FittedImage(None, "", None, None, "not-decoded")
    original = (image.width(), image.height())
    if max(original) <= max_px:
        return FittedImage(None, "", original, original, "within-limit")
    scaled = image.scaled(
        max_px,
        max_px,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    keep_png = data[:8] == b"\x89PNG\r\n\x1a\n"
    encoded = _encode(scaled, "PNG" if keep_png else "JPG")
    if encoded is None:
        log.warning(
            "cover art: the %d×%d image could not be re-encoded at %d px, so it "
            "is embedded as found",
            original[0],
            original[1],
            max_px,
        )
        return FittedImage(None, "", original, original, "encode-failed")
    return FittedImage(
        encoded,
        ".png" if keep_png else ".jpg",
        original,
        (scaled.width(), scaled.height()),
        "resized",
    )


def _encode(image: QImage, fmt: str) -> bytes | None:
    """``image`` as ``fmt`` bytes, or None if Qt's writer refused it."""
    if fmt == "JPG" and image.hasAlphaChannel():
        # JPEG has no transparency: flatten onto white, as a player would.
        flat = QImage(image.size(), QImage.Format.Format_RGB32)
        flat.fill(Qt.GlobalColor.white)
        painter = QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    raw = QByteArray()
    buffer = QBuffer(raw)
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly):
        return None
    quality = JPEG_QUALITY if fmt == "JPG" else -1
    # A str, though the stub says bytes: PySide6 6.11.3's runtime refuses bytes
    # here with ValueError and takes the format name as text (measured
    # 2026-12-05), so the stub, not the call, is wrong.
    ok = image.save(buffer, fmt, quality)  # type: ignore[call-overload]  # stub says bytes; the 6.11.3 runtime takes only str
    buffer.close()
    return bytes(raw.data()) if ok and raw.size() > 0 else None


def embed_source(image_path: Path, data: bytes, max_px: int) -> tuple[Path, str]:
    """The file to embed in the tracks, and a summary of any resize.

    ``image_path`` itself (and ``""``) when nothing needs resizing, or when the
    resized copy could not be written; otherwise a hidden resized copy beside it
    and a summary such as ``"3000×3000 to 1000×1000"``. The caller embeds the
    returned path, then calls :func:`discard_embed_source`. Never raises.
    """
    fitted = fit_for_embed(data, max_px)
    if fitted.data is None:
        return image_path, ""
    copy = image_path.with_name(_EMBED_STEM + fitted.extension)
    try:
        copy.write_bytes(fitted.data)
    except OSError as exc:
        log.warning(
            "cover art: could not write the resized copy %s (%s); embedding the "
            "full-size image",
            copy,
            exc,
        )
        return image_path, ""
    log.info(
        "cover art: the embedded copy is resized from %s (limit %d px); the "
        "saved cover file, if any, keeps the original",
        fitted.summary(),
        max_px,
    )
    return copy, fitted.summary()


def discard_embed_source(source: Path, image_path: Path) -> None:
    """Remove the resized copy :func:`embed_source` wrote; never the original."""
    if source == image_path:
        return
    try:
        source.unlink(missing_ok=True)
    except OSError as exc:  # a hidden leftover; log and move on
        log.warning("could not remove the resized cover copy %s: %s", source, exc)
